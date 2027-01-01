#!/usr/bin/env python3
"""identity_owner_dry_run.py -- READ ONLY: which live listings each owner rule moves, for the rating judge.

  scope-equal     an npm scope is the repository owner's only when the names are equal
  package-proof   an unscoped npm or a PyPI package joins a repository once the repository's side names it
  repository-id   a GitHub name whose repository id is no longer the stored one starts over, unassessed
  all             the three together (a listing can need two of them to move, so this is not their sum)

Each rule is measured on its own: the grouping the hourly sync uses (identity_rules.assign, with the stored
main listings and the proven links) is run over the whole register without the three rules, and again with
the one rule. A listing is written when its group or its shown answer differs. "Shown" is what its page
shows: the rating of its main listing (app/identity), as the registry holds it.

repository-id needs --harvest: the database holds one id per name, and the current one is in the importer's
harvest files. Without them the rule is reported as not measured, never as zero.

    DATABASE_URL=... python tools/evidence/identity_owner_dry_run.py --rule all --out DIR
        [--harvest 'D:/zo/runs/sprint200k/*.jsonl'] [--links identity_links.jsonl]

--links defaults to the file the sync itself reads; run this where that file is. SELECT only.
Writes DIR/<rule>.jsonl (only listings that change) and DIR/summary.json. Exit 0 = measured,
3 = a rule asked for could not be measured.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import bindparam, create_engine, text

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "canonical"), str(ROOT / "harvest")]
import identity_links  # noqa: E402
import identity_switch  # noqa: E402
import served_tier  # noqa: E402
from identity_rules import RULES_VERSION, SCORED_TIERS, assign, parse_listing  # noqa: E402

RULES = {"scope-equal": "scope_equal", "package-proof": "package_proof", "repository-id": None}
RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
_LISTINGS = ("SELECT server_id, registry_source, url, name, metadata, risk_tier FROM mcp_server_registry")


def _url(u: str) -> str:
    for old in ("postgres://", "postgresql://"):
        if u.startswith(old):
            return "postgresql+psycopg://" + u[len(old):]
    return u


# --------------------------------------------------------------------------- reading
def read_register(db, links):
    """({rule name or None: [Listing]}). Only the parsed listings are kept, not the metadata."""
    sets = {None: frozenset(), "scope-equal": frozenset({"scope_equal"}), "package-proof": frozenset({"package_proof"}),
            "all": frozenset({"scope_equal", "package_proof"})}
    out = {k: [] for k in sets}
    for row in db.execute(text(_LISTINGS).execution_options(stream_results=True, yield_per=10000)):
        plain = identity_links.apply(parse_listing(*row, owner_rules=frozenset()), links)
        for k, rules in sets.items():
            item = plain if k is None else identity_links.apply(parse_listing(*row, owner_rules=rules), links)
            out[k].append(plain if item == plain else item)
    return out


def by_ids(db, sql, ids) -> list:
    ids, rows = sorted(ids), []
    q = text(sql).bindparams(bindparam("ids", expanding=True))
    for i in range(0, len(ids), 5000):
        rows += db.execute(q, {"ids": ids[i:i + 5000]}).all()
    return rows


def read_harvest(pattern):
    """The harvest row read last for every GitHub name (sprint_import's own reading)."""
    import sprint_import as I
    newest, files, bad = {}, sorted(glob.glob(pattern)), 0
    for path in files:
        rows, n = I.rows_from_file(path)
        bad += n
        newest = I.newest_observations([*newest.values(), *rows])
    return newest, {"files": len(files), "unreadable_lines": bad, "names_with_an_id": len(newest)}


def repository_changes(db, newest):
    """({server_id: (stored id, current id)} the importer would reset, the ones it leaves, counts)."""
    import sprint_import as I
    stored = dict(db.execute(text("SELECT server_id, gh_repo_id FROM mcp_server_registry "
                                  "WHERE registry_source = 'github' AND gh_repo_id IS NOT NULL")).all())
    without = db.execute(text("SELECT count(*) FROM mcp_server_registry WHERE registry_source = 'github' "
                              "AND gh_repo_id IS NULL")).scalar()
    due = {sid: (old, r) for sid, old, r in I.changed_repositories(newest, stored)}
    reset, left, older = {}, {}, 0
    for sid, url, name, meta in by_ids(db, "SELECT server_id, url, name, metadata FROM mcp_server_registry "
                                           "WHERE server_id IN :ids", due):
        old, r = due[sid]
        if not I.read_later({"metadata": meta}, r):
            older += 1
            continue
        records = I.rating_records({"server_id": sid, "url": url, "name": name})
        (left if records else reset)[sid] = {"stored_id": old, "current_id": int(r[7]), "records": records}
    return reset, left, {"github_listings_with_a_stored_id": len(stored), "without_a_stored_id_not_compared": without,
                         "compared": len(stored.keys() & newest.keys()), "ids_that_differ": len(due),
                         "older_reading": older, "left_because_the_rating_rests_on_a_record": len(left),
                         "stopped_by_the_importers_cap": len(due) > I.REPO_CHANGE_CAP}


# --------------------------------------------------------------------------- comparing
def differences(before, after, was, now):
    """Ids whose identity or whose main listing's own rating differs."""
    return [i for i, a in after.items() if (a.identity_key, a.canonical_server_id) !=
            (before[i].identity_key, before[i].canonical_server_id)
            or was[a.canonical_server_id] != now[a.canonical_server_id]]


def write(db, path, rule, ids, before, after, was, now, items, reset):
    mains = {x[i].canonical_server_id for i in ids for x in (before, after)}
    info = {r[0]: r[1:] for r in by_ids(db, "SELECT server_id, name, url, description, registry_source "
                                            "FROM mcp_server_registry WHERE server_id IN :ids", set(ids) | mains)}
    held = {i for i, (name, url, description, _s) in info.items() if served_tier.held_back(name, description, url)}
    shown_model = {}
    if held:        # the pages show a hybrid version's rating for these, and hide every other one
        for sid, mv in by_ids(db, "SELECT DISTINCT server_id, model_version FROM mcp_llm_axis_scores "
                                  "WHERE server_id IN :ids", held):
            shown_model.setdefault(sid, set()).add(mv)

    def answer(main, tiers, started_over=()):
        if main in held and (main in started_over or not shown_model.get(main, set()) & served_tier.HYBRID_MODEL_VERSIONS):
            return "withheld"
        t = (tiers[main] or "").strip().upper()
        return t if t in SCORED_TIERS or t == "UNRATED" else "unassessed"

    n = Counter()
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for i in sorted(ids):
            name, url, _d, source = info[i]
            a, b = before[i], after[i]
            old, new = answer(a.canonical_server_id, was), answer(b.canonical_server_id, now, reset)
            changes = [k for k, d in (("answer", old != new), ("group", a.identity_key != b.identity_key),
                                      ("main_listing", a.canonical_server_id != b.canonical_server_id)) if d]
            if not changes:
                continue
            main = info[b.canonical_server_id]
            row = {"server_id": i, "name": name, "url": url, "source": source, "rule": rule, "changes": changes,
                   "answer_before": old, "answer_after": new,
                   "answer_rests_on": {"kind": "started over: another repository holds this name"
                                       if b.canonical_server_id in reset else
                                       "its own rating" if b.canonical_server_id == i else "its main listing's rating",
                                       "server_id": b.canonical_server_id, "name": main[0], "url": main[1],
                                       "records": identity_switch.protected(
                                           {"server_id": b.canonical_server_id, "name": main[0], "url": main[1]})},
                   "main_before": a.canonical_server_id, "main_after": b.canonical_server_id,
                   "group_before": a.identity_key, "group_after": b.identity_key,
                   "own_records": identity_switch.protected({"server_id": i, "name": name, "url": url}),
                   "package": items[i].package, "names_repository": items[i].repo or items[i].claimed_repo,
                   **({"repository_id": reset[i]} if i in reset else {})}
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            n["listings"] += 1
            for k in changes:
                n[k + "_changes"] += 1
            n["source " + str(source)] += 1
            if old != new:
                n[f"answer {old}->{new}"] += 1
                if old in RANK and new in RANK:
                    n["answer_rises" if RANK[new] > RANK[old] else "answer_falls"] += 1
                n["high_or_critical_no_longer_shown"] += old in ("HIGH", "CRITICAL") and new not in ("HIGH", "CRITICAL")
            n["listings_with_a_record"] += bool(row["own_records"])
            n["other_listings_moved"] += "group" in changes and not items[i].unproven and i not in reset
            # another listing of the group still carries the earlier repository's rating
            n["started_over_but_still_rated_by_another_listing"] += i in reset and new in RANK
    return dict(sorted((k, v) for k, v in n.items() if v or k == "listings")) or {"listings": 0}


def measure(db, rules, out: Path, links, harvest=None) -> dict:
    listings = read_register(db, links)
    stored = {i: (k, c) for i, k, c in db.execute(text(
        "SELECT server_id, identity_key, canonical_server_id FROM server_identity"))}
    current = {k: c for k, c in stored.values()}

    def grouped(items, reset=()):
        from dataclasses import replace
        items = [replace(l, risk_tier="unassessed") if l.server_id in reset else l for l in items]
        return {a.server_id: a for a in assign(items, current)}, {l.server_id: l.risk_tier for l in items}
    before, was = grouped(listings[None])
    out.mkdir(parents=True, exist_ok=True)
    summary = {"rules_version": RULES_VERSION, "listings": len(before), "proven_links": sum(map(bool, links.values())),
               # before any rule: listings whose stored main is not the one the old rules give now
               "stored_main_differs_before_any_rule": sum(
                   1 for i, a in before.items() if i in stored and stored[i][1] != a.canonical_server_id),
               "listings_without_a_stored_identity": sum(1 for i in before if i not in stored), "rules": {}}
    reset, repo_counts, repo_why = {}, None, None
    if harvest and {"repository-id", "all"} & set(rules):
        newest, read = read_harvest(harvest)
        if newest:
            reset, _left, repo_counts = repository_changes(db, newest)
            repo_counts.update(read)
            if not repo_counts["compared"]:
                # nothing was compared (no listing holds a stored repository id): that is not a zero
                repo_why = {"why": "no listing with a stored repository id was in the harvest rows; nothing compared",
                            "repository_ids": repo_counts}
                reset, repo_counts = {}, None
    for rule in rules:
        if rule in ("repository-id", "all") and repo_counts is None:
            summary["rules"][rule] = {"measured": False, **(repo_why or {"why": "needs --harvest with rows that carry a repository id"})}
            if rule == "repository-id":
                continue
        started = reset if rule in ("repository-id", "all") else {}
        items = listings[None if rule == "repository-id" else rule]
        after, now = grouped(items, started)
        ids = set(differences(before, after, was, now)) | started.keys()
        got = write(db, out / f"{rule}.jsonl", rule, ids, before, after, was, now, {l.server_id: l for l in items}, started)
        got["listings_left_without_proof"] = sum(l.unproven and "#claim:" in after[l.server_id].identity_key for l in items)
        if rule in ("repository-id", "all") and repo_counts is not None:
            got["repository_ids"] = repo_counts
        summary["rules"][rule] = {**{"measured": True}, **summary["rules"].get(rule, {}), **got}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rule", required=True, choices=[*RULES, "all"], help="one rule; all: each one, and the three together")
    ap.add_argument("--out", required=True)
    ap.add_argument("--harvest", help="glob of the importer's harvest files (for repository-id)")
    ap.add_argument("--links", help="identity_links file (default: the one the sync reads)")
    a = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        ap.error("DATABASE_URL is not set")
    rules = [*RULES, "all"] if a.rule == "all" else [a.rule]
    engine = create_engine(_url(url))
    with engine.connect() as db:
        if db.dialect.name == "postgresql":
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            db.execute(text("SET LOCAL statement_timeout = '900s'"))
        summary = measure(db, rules, Path(a.out), identity_links.load(a.links), a.harvest)
        db.rollback()
    print(json.dumps(summary, indent=1))
    return 0 if all(r["measured"] for r in summary["rules"].values()) else 3


if __name__ == "__main__":
    sys.exit(main())
