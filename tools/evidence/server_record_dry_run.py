#!/usr/bin/env python3
"""server_record_dry_run.py -- READ ONLY: every live listing whose shown rating changes because one
server now gives one answer, for the rating judge to read before the change is served.

The rule (rating judge, 2026-12-31): the most severe standing record on any listing of a server (a
public report, a version floor, a decided rating) is the server's one answer. A report on a repository
covers links into its sub-folders and needs no model score beneath it, and the agent-payments hold hides
the model's labels, not a record. A decision below Critical does not lift the cap of a verified organisation
or host: that listing keeps its tier and its page carries the finding as a note.

"Answer" is what the listing's page shows: a second listing of a server shows its main listing's answer.
  before  recomputed here: exact repository links only, a listing's own records only, the hold first
  after   app/public_pages.load_public_view, the code that serves the page
Each changed row names the record behind the new answer, looked up here a second time in the tables
themselves. A row is flagged when it does not move to exactly the tier that record states, when a more
severe record on the same server is not the one shown, or when the rating goes down.

Writes into --out (nothing is written to the database, the session is read-only):
  rating_changes.jsonl  one line per listing whose rating changes
  package_facts.jsonl   listings whose rating stays and whose page gains what the advisory files say about
                        their package (the dated note, the Versions table, the version answer)
  capped_decisions.jsonl  listings whose rating stays at a verified publisher's cap and whose page gains the
                        note about a decision
  summary.json          counts per rule and the flagged ids. Exit code 2 when any row is flagged.

    DATABASE_URL=... python tools/evidence/server_record_dry_run.py --out <dir>

Switches not set in the environment are read from fly.toml, and the served model versions from
tools/rescore/serving_allowlist.txt and serving_version_order.txt, so the answers are the live site's.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "rescore")]

import decided_rating_changes as D  # noqa: E402
import rating_evidence as R  # noqa: E402
import served_tier as ST  # noqa: E402
import trust_gating_override as T  # noqa: E402
import version_floors as F  # noqa: E402

WITHHELD = "WITHHELD"
RANK = {t: i for i, t in enumerate(ST.TIERS)}
SWITCHES = ("VERSION_AWARE_RATING", "RATING_CHANGE_GATE", "RATING_CHANGE_GATE_TIERS", "UNRATED_DISPLAY",
            "VERSION_RATINGS", "COMPROMISED_VERSIONS_NOTE")
CHUNK = 5000


def live_settings() -> None:
    """Fill in, from the checked-in files, every setting of the live site the environment leaves out."""
    fly = (ROOT / "fly.toml").read_text(encoding="utf-8")
    for name in SWITCHES:
        m = re.search(rf'^\s*{name}\s*=\s*"([^"]*)"', fly, re.M)
        if m:
            os.environ.setdefault(name, m.group(1))
    import importlib.util
    # by path: tools/ holds an older module of the same name
    spec = importlib.util.spec_from_file_location(
        "rescore_tier_backfill", ROOT / "tools" / "rescore" / "apply_risk_tier_backfill.py")
    B = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(B)
    for name, value in (("SERVING_FULL_MODEL_ALLOWLIST", B._allowlist()),
                        ("SERVING_MODEL_VERSION_ORDER", B._version_order())):
        if value and not os.environ.get(name):
            os.environ[name] = ",".join(value)


def open_session(url: str):
    """A session that cannot write."""
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.db import _normalize_url
    eng = create_engine(_normalize_url(url))

    @event.listens_for(eng, "connect")
    def _read_only(con, _record):
        cur = con.cursor()
        cur.execute("PRAGMA query_only = ON" if eng.dialect.name == "sqlite" else
                    "SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        cur.close()
        con.commit()
    return sessionmaker(bind=eng)()


# ---------------------------------------------------------------- the answer before the change
def _exact_report(url):
    key = T._repo_key(url)
    return T.REPORTED_REPOS.get(key) if key else None


@contextlib.contextmanager
def _exact_links_only():
    now, T.reported_repo = T.reported_repo, _exact_report
    try:
        yield
    finally:
        T.reported_repo = now


def answer_before(db, server_id: str) -> str:
    from app import rating_view as RV
    from app.models import McpServerRegistry
    from verdict_breakdown_api import _latest_model_version
    reg = db.get(McpServerRegistry, server_id)
    mv = _latest_model_version(db, server_id)
    if ST.is_hidden(reg.name, reg.description, reg.url, mv):
        return WITHHELD
    if mv is None:
        return ST.UNASSESSED
    with _exact_links_only():
        labels = RV._served_labels(db, server_id)
        if (labels.get("overall_risk") or "").upper() not in RANK:      # no label stayed no label
            return ST.UNASSESSED
        tier = ST.published_tier(reg.url, reg.name, labels, T.trust_gate(reg.url, reg.name, labels,
                                                                                reg.registry_source))
        return RV.published(db, reg, labels, tier)[0] or ST.UNASSESSED


def answer_after(view: dict) -> str:
    if view["held_back"]:
        return WITHHELD
    return R.UNRATED if view["status"] == "unrated" else (view["tier"] or ST.UNASSESSED)


# ---------------------------------------------------------------- what the tables state, read on its own
def stated(url) -> list:
    """[{"rule", "tier", "id", "source", "date", "url"}] for every record in the tables about this link."""
    out = []
    entry = F.FLOORS.get(F.package_of(url)) if F.enabled() else None
    if entry and entry.get("state") in F.FINDINGS:
        out.append({"rule": "version_floor", "tier": "CRITICAL", "id": entry["advisory"], "source": F.SOURCE,
                    "date": entry["date"], "url": F.RECORD_URL.format(id=entry["advisory"])})
    m = re.match(r"^(?:git\+)?(?:https?://)?(?:www\.)?github\.com/+([^/?#]+)/([^/?#]+)([^?#]*)", url or "", re.I)
    if not m:
        return out
    repo, exact = f"{m[1]}/{re.sub(r'[.]git$', '', m[2], flags=re.I)}".lower(), not m[3].strip("/")
    rep = T.REPORTED_REPOS.get(repo)
    if rep and (exact or rep.get("kind") != "own_review"):
        out.append({"rule": "judge_decision" if rep.get("kind") == "own_review" else "public_report",
                    "tier": "CRITICAL", "id": repo, "source": rep["source"], "date": rep["date"], "url": rep["url"]})
    for table, on in ((D.DECIDED, D.enabled()), (D.DECIDED_TIERS, D.tiers_enabled())):
        e = table.get(repo) if on and exact else None
        if e:
            out.append({"rule": "judge_decision", "tier": e.get("tier", "CRITICAL"), "id": e["decision_id"],
                        "source": D.SOURCE, "date": e["date"], "url": e["url"]})
    return out


def reached_by(before: str, own_url, record_url, unscored: bool = False) -> str:
    """Which part of the rule brings the record to this answer. No model score comes first, held or not."""
    if unscored:
        return "no_model_score"
    if record_url != own_url:
        return "other_listing"
    if before == WITHHELD:
        return "through_the_hold"
    return "sub_folder" if T.reported_repo(own_url) and not _exact_report(own_url) else "same_link"


def verified_publisher(url, name) -> bool:
    """The listing's own link is a verified organisation's or host's, so its cap holds."""
    return not T.is_masquerade(url, name) and (T.github_org(url) in T.VERIFIED_GITHUB_ORGS
                                               or T._host_verified(T.host_of(url)))


# ---------------------------------------------------------------- the run
def candidates(db) -> tuple:
    """(ids of listings a record names, ids of listings of a package the advisory files know, all read).
    Only a server with one of these among its listings can change."""
    from sqlalchemy import select

    from app import compromised_versions as C
    from app import version_ratings_store as VS
    from app.models import McpServerRegistry as Reg
    named, packages, seen, last = [], [], 0, ""
    while True:
        rows = db.execute(select(Reg.server_id, Reg.url).where(Reg.server_id > last)
                          .order_by(Reg.server_id).limit(CHUNK)).all()
        if not rows:
            return named, packages, seen
        seen, last = seen + len(rows), rows[-1][0]
        named += [s for s, u in rows if stated(u) or T.reported(u) or T.judge_decision(u)]
        packages += [s for s, u in rows if C.compromised_versions(u) or VS.for_url(u)]


def run(db) -> dict:
    from sqlalchemy import select

    from app import public_pages as P
    from app.identity import canonical_of, identity_ids
    from app.models import McpServerRegistry as Reg
    named, packages, seen = candidates(db)
    changes, facts, notes, summary = [], [], [], Counter()
    for main in sorted({canonical_of(db, s) for s in named + packages}):
        ids = identity_ids(db, main)
        regs = {r.server_id: r for r in db.execute(select(Reg).where(Reg.server_id.in_(ids))).scalars()}
        own, before = regs[main], answer_before(db, main)
        view = P.load_public_view(db, main)
        after, report = answer_after(view), view.get("report")
        if P.decision_note(view):
            d = view["capped_decision"]
            notes += [{"server_id": i, "name": regs[i].name, "url": regs[i].url, "answer": after, "main_listing": main,
                       "decision_id": d["decision_id"], "decided_tier": d["tier"], "note": P.decision_note(view)}
                      for i in ids if i in regs]
        if before == after:
            adds = [u for u in view["package_urls"] if u != own.url]
            has = P._compromised_versions_html(view) + P._versions.section_html(view)
            had = {**view, "package_urls": [own.url]}
            if adds and has != P._compromised_versions_html(had) + P._versions.section_html(had):
                facts += [{"server_id": i, "name": regs[i].name, "url": regs[i].url, "answer": after,
                           "main_listing": main, "packages": adds} for i in ids if i in regs]
            continue
        about = (report or {}).get("listing_url") or own.url
        records = stated(about) if report else []
        record = max(records, key=lambda r: RANK[r["tier"]], default=None)
        # A decision below Critical does not count against a verified publisher's cap.
        capped = verified_publisher(own.url, own.name)
        worst = max((RANK[r["tier"]] for g in regs.values() for r in stated(g.url)
                     if r["tier"] == "CRITICAL" or not (capped or verified_publisher(g.url, g.name))), default=-1)
        why = []
        if record is None or record["tier"] != after:
            why.append("does not move to the tier its record states")
        if worst > RANK.get(after, -1):
            why.append("a more severe record on this server is not the one shown")
        if RANK.get(after, -1) < RANK.get(before, -1):
            why.append("the rating goes down")
        if capped and record and record["rule"] == "judge_decision" and record["tier"] != "CRITICAL":
            why.append("a decision below Critical lifts a verified publisher's cap")
        rule = f"{record['rule'] if record else 'none'}/{reached_by(before, own.url, about, bool(view.get('unscored')))}"
        for i in ids:
            if i not in regs:
                continue
            summary[rule] += 1
            changes.append({
                "server_id": i, "name": regs[i].name, "url": regs[i].url, "main_listing": main,
                "answer_before": before, "answer_after": after, "rule": rule,
                "record": {**record, "listing_url": about} if record else None,
                # A Critical record outranks the publisher cap; shown so the judge can look at these first.
                "recognised_publisher": capped,
                "flags": why})
    flagged = [c["server_id"] for c in changes if c["flags"]]
    return {"changes": changes, "facts": facts, "notes": notes, "summary": {
        "listings_read": seen, "listings_named_by_a_record": len(named), "rating_changes": len(changes),
        "per_rule": dict(sorted(summary.items())),
        "movements": dict(sorted(Counter(f"{c['answer_before']}>{c['answer_after']}" for c in changes).items())),
        "package_facts_only": len(facts), "capped_decision_notes": len(notes), "flagged": flagged, "switches": {k: os.environ.get(k) for k in SWITCHES}}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="folder for the four files")
    a = ap.parse_args(argv)
    if not os.environ.get("DATABASE_URL"):
        ap.error("DATABASE_URL is not set")
    live_settings()
    db = open_session(os.environ["DATABASE_URL"])
    try:
        got = run(db)
    finally:
        db.close()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("rating_changes", got["changes"]), ("package_facts", got["facts"]),
                       ("capped_decisions", got["notes"])):
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(got["summary"], indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(got["summary"], indent=1, sort_keys=True))
    return 2 if got["summary"]["flagged"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
