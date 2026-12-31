#!/usr/bin/env python3
"""published_tier_dry_run.py -- READ ONLY: every listing whose overall tier on the per-server score
routes changes when those routes answer the published tier instead of the model's own label.

Surfaces compared, before and after:
  score_routes              overall_risk on GET /export/{id}, /servers/{id}/risk_axes (without ?version=),
                            /axis-scores/summary/{id} and /servers/{id}/axis-scores-summary (one answer)
  detail.risk_tier          GET /verdict/{id}/detail
  detail.verdict            the same route's `verdict` field
  detail.axes.overall_risk  the same route's overall axis label

"After" is what the served code answers: app.rating_view.published_scores and the detail route itself.
"Before" is the earlier rule, kept in this file. An alias listing answers as its canonical, so it is
listed too, with `answers_as`. A null answer means the route shows no overall tier.

Output: JSONL, one line per (listing, surface) that changes: server_id, name, url, surface,
answer_before, answer_after, rule, record. A duplicate has the rule duplicate_of_main, and main_rule is
the rule of the main listing that answers for it. The totals per rule go to stdout, with off_record: lines
whose new answer is not the tier their record states (must be 0).

The rating switches are read from the environment, and when unset from fly.toml, so the answers are the
site's. A SERVING_* setting that lives only on the site must be given in the environment. The totals
print every switch used. SELECT only: the session is read-only.

    DATABASE_URL=... python tools/evidence/published_tier_dry_run.py --out changes.jsonl
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SWITCHES = ("RATING_CHANGE_GATE", "RATING_CHANGE_GATE_TIERS", "VERSION_AWARE_RATING", "VERSION_RATINGS",
            "UNRATED_DISPLAY", "IDENTITY_RESOLVE", "SERVING_FULL_MODEL_ALLOWLIST",
            "SERVING_MODEL_VERSION_ORDER")
RECORD_KEYS = ("kind", "source", "date", "url", "decision_id", "advisory", "state", "old_tier", "tier")
SCORE, TIER, VERDICT, AXIS = "score_routes", "detail.risk_tier", "detail.verdict", "detail.axes.overall_risk"


def site_switches(path: Path = ROOT / "fly.toml") -> None:
    """Fill in each unset switch from the site's checked-in settings."""
    env = tomllib.loads(path.read_text(encoding="utf-8")).get("env", {})
    for k in SWITCHES:
        if k in env:
            os.environ.setdefault(k, str(env[k]))


def read_only_session(url: str):
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.db import _normalize_url
    eng = create_engine(_normalize_url(url))

    @event.listens_for(eng, "connect")
    def _read_only(conn, _record):
        cur = conn.cursor()
        cur.execute("PRAGMA query_only = ON" if eng.dialect.name == "sqlite"
                    else "SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        cur.close()
        if eng.dialect.name != "sqlite":
            conn.commit()
    return sessionmaker(bind=eng, autoflush=False)()


def newest_per_axis(rows) -> list:
    from server_axis_scores_summary_router import _recency
    from serving_model_allowlist import serving_model_allowlist
    allowed, newest = serving_model_allowlist(), {}
    for r in rows:
        if allowed is not None and r.model_version not in allowed:
            continue
        if r.axis_name not in newest or _recency(r) > _recency(newest[r.axis_name]):
            newest[r.axis_name] = r
    return [newest[k] for k in sorted(newest)]


def _overall(rows):
    return next((r.label for r in rows if r.axis_name == "overall_risk"), None)


def old_detail(db, reg, rows) -> dict:
    """The detail route's three tier fields under the earlier rule."""
    import served_tier as S
    import verdict_axis_detail_api as D
    from app import rating_view as RV
    mv = D._latest_model_version(db, reg.server_id)
    if mv is None or S.is_hidden(reg.name, reg.description, reg.url, mv):
        return {TIER: None, VERDICT: None, AXIS: None}
    labels = {r.axis_name: r.label for r in rows if r.model_version == mv and r.label}
    tier = D._compute_risk_tier(labels)
    if RV.published(db, reg, labels, tier)[0] == RV.R.UNRATED:
        return {TIER: RV.R.UNRATED, VERDICT: RV.R.UNRATED, AXIS: None}
    return {TIER: tier, VERDICT: reg.risk_tier, AXIS: labels.get("overall_risk")}


def new_detail(db, sid) -> dict:
    from fastapi import HTTPException

    from verdict_axis_detail_api import get_verdict_axis_detail
    try:
        d = get_verdict_axis_detail(sid, db)
    except HTTPException:
        return {TIER: None, VERDICT: None, AXIS: None}
    axis = d.axes.get("overall_risk")
    return {TIER: d.risk_tier, VERDICT: d.verdict, AXIS: axis.label if axis else None}


def surely_same(reg, rows) -> bool:
    """True only when no surface can change, decided without a query: one label everywhere, no record,
    and enough answered axes that the Unrated rule cannot apply whatever our own checks found."""
    import rating_evidence as R
    import served_tier as S
    from serving_version_order import serving_version_order
    if serving_version_order() or len({r.model_version for r in rows}) != 1:
        return False
    labels = {r.axis_name: r.label for r in rows if r.label}
    gate = S.gate(reg.url, reg.name, labels)
    tier = S.published_tier(reg.url, reg.name, labels, gate)
    if not tier or gate["report"] or not (tier == labels.get("overall_risk") == reg.risk_tier):
        return False
    return not (R.enabled() and tier in R.WITHHOLDABLE and any(
        R.assess(labels, reg.description, reg.name, kind)["too_thin"] for kind in R.KIND_PHRASES))


def changes_for(db, reg, rows) -> list:
    """[(surface, before, after, rule, record)] for one listing answered as itself."""
    from app import rating_view as RV
    picked = newest_per_axis(rows)
    before = {SCORE: _overall(RV.shown_scores(db, picked)), **old_detail(db, reg, rows)}
    after = {SCORE: _overall(RV.published_scores(db, reg.server_id, picked)[0]), **new_detail(db, reg.server_id)}
    if before == after:
        return []
    o = RV.published_overall(db, reg)
    report = o["gate"]["report"]
    record = {k: report[k] for k in RECORD_KEYS if k in report} if report else {}
    if o["rule"] == "publisher_cap":
        record = {"trust_basis": o["gate"]["trust_basis"], "model_tier": o["gate"]["original_overall_risk"]}
    return [(s, before[s], after[s], o["rule"], record) for s in before if before[s] != after[s]]


def off_record(after, rule, record, surface) -> bool:
    """The new answer is not the tier the record states. A CRITICAL axis may still raise detail.risk_tier."""
    from trust_gating_override import CAP_TIER, REPORTED_TIER
    if surface == TIER and after == "CRITICAL":
        return False
    want = {"public_report": REPORTED_TIER, "version_floor": REPORTED_TIER, "own_review": REPORTED_TIER,
            "decided_tier": record.get("tier"), "publisher_cap": CAP_TIER}
    return rule in want and after != want[rule]


def run(db, write, batch: int = 1000, progress=None) -> dict:
    from sqlalchemy import select

    from app import rating_view as RV
    from app.identity import canonical_map, enabled
    from app.models import McpLlmAxisScore as Score, McpServerRegistry as Reg, ServerIdentity as Ident
    import served_tier as S

    seen, scored, off, last, changed = 0, 0, 0, "", {}
    listings, per_rule, moves = set(), collections.Counter(), collections.Counter()

    def emit(reg, found, answers_as=None):
        nonlocal off
        listings.add(reg.server_id)
        for surface, before, after, rule, record in found:
            shown_rule = "duplicate_of_main" if answers_as else rule
            per_rule[f"{surface}|{shown_rule}"] += 1
            moves[f"{surface}|{before}->{after}"] += 1
            off += off_record(after, rule, record, surface)
            write({"server_id": reg.server_id, "name": reg.name, "url": reg.url, "surface": surface,
                   "answer_before": before, "answer_after": after, "rule": shown_rule, "record": record,
                   **({"answers_as": answers_as, "main_rule": rule} if answers_as else {})})

    while True:
        regs = db.execute(select(Reg).where(Reg.server_id > last).order_by(Reg.server_id)
                          .limit(batch)).scalars().all()
        if not regs:
            break
        last, ids = regs[-1].server_id, [r.server_id for r in regs]
        canon, scores = canonical_map(db, ids), collections.defaultdict(list)
        for r in db.execute(select(Score).where(Score.server_id.in_(ids))).scalars():
            scores[r.server_id].append(r)
        for reg in regs:
            seen += 1
            rows = scores.get(reg.server_id)
            if not rows:
                continue
            scored += 1
            if surely_same(reg, rows):
                continue
            if canon[reg.server_id] != reg.server_id and not (
                    S.held_back(reg.name, reg.description, reg.url)
                    and RV.pool_safe_canonical(db, reg.server_id) == reg.server_id):
                continue                                   # answered by its canonical: see below
            found = changes_for(db, reg, rows)
            if found:
                changed[reg.server_id] = found
                emit(reg, found)
        db.rollback()
        db.expunge_all()
        if progress:
            progress(seen, len(listings))

    mains = sorted(changed) if enabled() else []
    for i in range(0, len(mains), batch):
        aliases = db.execute(select(Reg).join(Ident, Ident.server_id == Reg.server_id).where(
            Ident.canonical_server_id.in_(mains[i:i + batch]),
            Ident.canonical_server_id != Ident.server_id).order_by(Reg.server_id)).scalars().all()
        for reg in aliases:
            main_id = RV.pool_safe_canonical(db, reg.server_id)
            if main_id != reg.server_id and main_id in changed:
                emit(reg, changed[main_id], main_id)
        db.rollback()
        db.expunge_all()
    return {"listings_read": seen, "listings_scored": scored, "listings_changed": len(listings),
            "changes_per_surface_and_rule": dict(sorted(per_rule.items())),
            "moves": dict(sorted(moves.items())), "off_record": off,
            "switches": {k: os.environ.get(k) for k in SWITCHES}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="JSONL file to write")
    ap.add_argument("--batch", type=int, default=1000)
    a = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    if not url:
        ap.error("DATABASE_URL is not set")
    site_switches()
    db = read_only_session(url)
    try:
        with open(a.out, "w", encoding="utf-8") as f:
            totals = run(db, lambda row: f.write(json.dumps(row, ensure_ascii=False) + "\n"), a.batch,
                         lambda n, c: print(f"{n} read, {c} changed", file=sys.stderr))
    finally:
        db.close()
    print(json.dumps(totals, indent=2))
    return 1 if totals["off_record"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
