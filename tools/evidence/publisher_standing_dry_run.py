#!/usr/bin/env python3
"""publisher_standing_dry_run.py -- READ ONLY: every listing whose public answer changes under one
publisher-standing rule of trust_gating_override.py, for the rating judge.

Each rule is decided separately, so each is measured separately: "before" is the module with none of
the RULES below in force, "after" is the module with only the named rule in force ("all": every rule).
A rule this checkout does not hold is reported as not present, never as zero.

The answer is the one the listing's page gives: app.public_pages.load_public_view on the listing that
answers for it (app/identity), run twice, plus the possible-impersonation flag. A listing whose rating
is withheld stays withheld here: neither side names a tier.

    DATABASE_URL=<url> python tools/evidence/publisher_standing_dry_run.py --rule all --out <dir>

Every row says in `evidence` what shows that the publisher is not the one its link or name suggests,
read from the listing that gives the answer. Nothing shown against a publisher must mean no row: a row
without evidence is a fault in the rule, is counted in `rows_without_evidence`, and the exit code is 3.

Writes <out>/<rule>.jsonl (only listings whose answer changes) and <out>/<rule>.summary.json. Prints
the summaries, which hold totals only. Exit 0 = measured; 2 = a named rule is not in this checkout; 3 = a row has no evidence.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "rescore")]

import trust_gating_override as T  # noqa: E402

# rule -> (the name in trust_gating_override that carries it, that name's value with the rule off)
RULES = {
    "registry_namespace": ("_other_account", lambda: lambda org, name, source: None),
    "customer_named_hosts": ("CUSTOMER_NAMED_SUFFIXES", tuple),
    "dot_segments": ("_has_dot_segment", lambda: lambda path: False),
    "brand_in_name_part": ("_label_parts", lambda: lambda label: [label]),
}
ORDER = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
CHUNK = 1000


def available() -> list:
    return [r for r, (attr, _) in RULES.items() if hasattr(T, attr)]


@contextlib.contextmanager
def in_force(*rules):
    """trust_gating_override with only these rules in force. Restored on exit."""
    saved = {}
    try:
        for rule in available():
            if rule in rules:
                continue
            attr, off = RULES[rule]
            saved[attr] = getattr(T, attr)
            setattr(T, attr, off())
        yield
    finally:
        for attr, value in saved.items():
            setattr(T, attr, value)


def _standing(url, name, source) -> tuple:
    """Everything these rules can move, before any label is read."""
    g = T.trust_gate(url, name, {}, source)
    return g["trust_basis"], g["standing_org"], g["masquerade_flag"], T._repo_key(url)


def _registry(db):
    """(server_id, name, url, source) of every listing, in pages, so no cursor stays open."""
    from sqlalchemy import select

    from app.models import McpServerRegistry as Reg
    last = ""
    while True:
        rows = db.execute(select(Reg.server_id, Reg.name, Reg.url, Reg.registry_source).where(Reg.server_id > last)
                          .order_by(Reg.server_id).limit(5000)).all()
        if not rows:
            return
        yield from rows
        last = rows[-1][0]


def touched(db, rules) -> tuple:
    """({rule: ids whose standing or flag the rule moves}, listings read)."""
    out, total = {r: set() for r in rules}, 0
    page = []

    def flush():
        with in_force():
            old = [_standing(u, n, s) for _, n, u, s in page]
        for rule in rules:
            with in_force(*(available() if rule == "all" else [rule])):
                out[rule] |= {sid for (sid, n, u, s), was in zip(page, old) if _standing(u, n, s) != was}

    for row in _registry(db):
        page.append(tuple(row))
        total += 1
        if len(page) == 5000:
            flush()
            page = []
    flush()
    return out, total


def _families(db, ids) -> dict:
    """{server_id: every listing of its server} for these listings and all others of the same servers. One
    server gives one answer, and a record on any listing of it counts, so a rule that moves one listing can
    change what the others show."""
    from sqlalchemy import select

    from app.models import ServerIdentity as SI
    ids, main = sorted(ids), {}
    for i in range(0, len(ids), CHUNK):
        main.update((s, m) for s, m in db.execute(select(SI.server_id, SI.canonical_server_id).where(
            SI.server_id.in_(ids[i:i + CHUNK]))))
    servers = {m: {m} for m in (main.get(s, s) for s in ids)}
    mains = sorted(servers)
    for i in range(0, len(mains), CHUNK):
        for sid, m in db.execute(select(SI.server_id, SI.canonical_server_id).where(
                SI.canonical_server_id.in_(mains[i:i + CHUNK]))):
            servers[m].add(sid)
    return {s: members for members in servers.values() for s in members}


def answer(db, sid) -> dict:
    """What the public page says for this listing under the rules now in force."""
    from app.public_pages import load_public_view
    v = load_public_view(db, sid)
    if v is None:
        return {"status": "not_listed"}
    flag = T.is_masquerade(v["url"], v["name"])
    if v["held_back"]:
        return {"status": "withheld", "tier": None, "impersonation_flag": flag}
    rep, whose = v.get("report"), f" ({v['cap_org']})" if v.get("cap_org") else ""
    if rep:
        record = "decision " + str(rep.get("decision_id") or rep.get("date")) if rep.get("decision_id") \
            or rep.get("kind") == "decided_tier" else f"{rep.get('kind') or 'report'}: {rep.get('source')}"
    elif v["trusted_cap"] and v.get("cap_lowered"):
        record = "cap: " + str(v.get("cap_basis")) + whose
    else:
        record = "rule: unrated" if v["status"] == "unrated" else "model label"
    return {"status": v["status"], "tier": v["tier"], "model_tier": v.get("cap_raw_tier"),
            "standing": str(v.get("cap_basis")) + whose if v["trusted_cap"] else None,
            "impersonation_flag": flag, "record": record}


def evidence(rules, url, name, source) -> list:
    """Plain sentences: what in this listing shows that the publisher is not the one suggested."""
    out, org, host = [], T.github_org(url), T.host_of(url) or ""
    if "registry_namespace" in rules and org in T.VERIFIED_GITHUB_ORGS:
        account = T._other_account(org, name, source)
        if account:
            out.append(f"The official MCP Registry verified that the GitHub account '{account}' listed this entry; "
                       f"the repository it names belongs to the organisation '{org}'. " +
                       (f"'{account}' is itself a verified organisation, so the entry has the standing of "
                        f"'{account}', not of '{org}'." if account in T.VERIFIED_GITHUB_ORGS else
                        f"'{account}' is not a verified organisation, so the entry has no organisation standing."))
    if "customer_named_hosts" in rules:
        out += [f"The host's first label '{host.split('.')[0]}' is a name chosen by a customer of the service "
                f"at '{s.lstrip('.')}'; the host is the customer's." for s in T.CUSTOMER_NAMED_SUFFIXES
                if host.endswith(s)]
    if "dot_segments" in rules:
        with in_force(*(r for r in available() if r != "dot_segments")):
            named = T.github_org(url)
        opened = T._opened_owner(url)
        if named and org is None and named != opened:
            out.append(f"The link's first path part is '{named}', but its path has dot segments and opens "
                       f"'{opened or 'the home page'}'.")
    if "brand_in_name_part" in rules:
        with in_force(*(r for r in available() if r != "brand_in_name_part")):
            whole = T.is_masquerade(url, name)
        if not whole and T.is_masquerade(url, name):
            for label in [org or "", *host.split(".")]:
                out += [f"The part '{p}' of '{label}' is a changed spelling of the brand '{T._fold(p)}'."
                        for p in T._label_parts(label)
                        if T._fold(p) in T.WELL_KNOWN_BRANDS and T._plain(p) != T._fold(p)]
    return out


def directions(was: dict, now: dict) -> list:
    a, b, out = was.get("tier"), now.get("tier"), []
    if a != b:
        if a in ORDER and b in ORDER:
            out.append("raised" if ORDER[b] > ORDER[a] else "lowered")
        else:
            out.append("rating_shown" if b in ORDER else "rating_not_shown")
    if was.get("impersonation_flag") != now.get("impersonation_flag"):
        out.append("flag_added" if now.get("impersonation_flag") else "flag_removed")
    if was.get("standing") != now.get("standing"):
        out.append("standing_changed")
    return out or ["wording_only"]


def measure(db, rule, moved) -> tuple:
    """(rows whose answer changes, summary) for one rule."""
    from sqlalchemy import select

    from app import rating_view as RV
    from app.models import McpServerRegistry as Reg
    on = available() if rule == "all" else [rule]
    family = _families(db, moved)
    ids = sorted(family)
    basis = {s: RV.pool_safe_canonical(db, s) for s in ids}
    before, after = {}, {}
    with in_force():
        for b in set(basis.values()):
            before[b] = answer(db, b)
    with in_force(*on):
        for b in set(basis.values()):
            after[b] = answer(db, b)
    rows, count, moves = [], collections.Counter(), collections.Counter()
    still_capped = unproven = 0
    for sid in ids:
        was, now = before[basis[sid]], after[basis[sid]]
        if was == now:
            continue
        reg = db.execute(select(Reg.name, Reg.url, Reg.registry_source).where(Reg.server_id == sid)).first()
        if reg is None:
            continue
        why = []                        # from the listing that answers, else from the one the rule moved
        for s in [basis[sid], *sorted(family[sid] & set(moved))]:
            src = db.execute(select(Reg.name, Reg.url, Reg.registry_source).where(Reg.server_id == s)).first()
            why = why or (evidence(on, src[1], src[0], src[2]) if src else [])
        unproven += not why
        way = directions(was, now)
        count.update(way)
        moves[f"{was.get('tier') or was['status']}->{now.get('tier') or now['status']}"] += 1
        still_capped += now.get("record") == "cap: model_estimate"
        rows.append({"rule": rule, "server_id": sid, "name": reg[0], "url": reg[1], "source": reg[2],
                     "answered_by": basis[sid], "directions": way, "answer_before": was, "answer_after": now,
                     "states_the_answer": now.get("record"), "evidence": " ".join(why) or None})
    return rows, {
        "rule": rule, "listings_whose_standing_or_flag_moves": len(moved), "listings_looked_at": len(ids),
        "answers_changed": len(rows), "directions": dict(sorted(count.items())),
        "tiers": dict(sorted(moves.items())),
        "still_lowered_by_the_model_maintainer_label": still_capped,
        "rows_without_evidence": unproven,
        "next_step": "zero live changes" if not rows else
                     "rework the rule: a row has no evidence" if unproven else "packet to the judge"}


def run(db, rules) -> dict:
    """{rule: (rows, summary)}; a rule not in this checkout gives (None, summary)."""
    held = available()
    here = [r for r in rules if r == "all" or r in held]
    moved, total = touched(db, here)
    out = {}
    for rule in rules:
        if rule not in here:
            out[rule] = (None, {"rule": rule, "next_step": "not in this checkout"})
            continue
        rows, summary = measure(db, rule, moved[rule])
        summary["listings_total"] = total
        if rule == "all":
            summary["rules"] = held
        out[rule] = (rows, summary)
    return out


def write(results: dict, out_dir) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for rule, (rows, summary) in results.items():
        if rows is not None:
            (out / f"{rule}.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
        (out / f"{rule}.summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")


def live_settings() -> dict:
    """The display switches the live site runs with: fly.toml [env], and the checked-in copies of the
    model-version settings. Anything already in the environment wins."""
    import tomllib

    import apply_risk_tier_backfill as B
    env = {k: str(v) for k, v in tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8")).get("env", {}).items()
           if k not in ("DATABASE_URL", "APP_ENV", "PORT")}
    env["SERVING_FULL_MODEL_ALLOWLIST"] = ",".join(B._allowlist_from_file() or [])
    env["SERVING_MODEL_VERSION_ORDER"] = ",".join(B._version_order() or [])
    return {k: v for k, v in env.items() if v and k not in os.environ}


def read_only_session(url: str):
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.db import _normalize_url
    engine = create_engine(_normalize_url(url))

    @event.listens_for(engine, "connect")
    def _read_only(dbapi, _record):
        cur = dbapi.cursor()
        if engine.dialect.name == "postgresql":
            cur.execute("SET default_transaction_read_only = on")
            cur.execute("SET statement_timeout = '600s'")
        elif engine.dialect.name == "sqlite":
            cur.execute("PRAGMA query_only = ON")
        cur.close()
        dbapi.commit()
    return sessionmaker(bind=engine, autoflush=False)()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rule", required=True, choices=[*RULES, "all"],
                    help="one rule on its own, or all: each rule on its own and then all together")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        ap.error("DATABASE_URL is not set")
    db = read_only_session(url)
    try:
        results = run(db, [*RULES, "all"] if a.rule == "all" else [a.rule])
    finally:
        db.close()
    write(results, a.out)
    print(json.dumps([s for _, s in results.values()], indent=1))
    if any(s.get("rows_without_evidence") for _, s in results.values()):
        return 3
    return 2 if any(rows is None for rows, _ in results.values()) else 0


if __name__ == "__main__":
    os.environ.update(live_settings())
    sys.exit(main())
