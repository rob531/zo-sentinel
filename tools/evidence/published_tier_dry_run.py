#!/usr/bin/env python3
"""published_tier_dry_run.py -- READ ONLY: every listing whose overall tier on the per-server score
routes or the verdict detail route changes when they answer the published tier in every tier field.

Surfaces compared, before and after:
  score_routes              overall_risk on GET /export/{id}, /servers/{id}/risk_axes (without ?version=),
                            /axis-scores/summary/{id} and /servers/{id}/axis-scores-summary (one answer)
  detail.risk_tier          GET /verdict/{id}/detail
  detail.verdict            the same route's `verdict` field
  detail.axes.overall_risk  the same route's overall axis label
  detail.derived            the same route's derived.published_overall_risk

"After" is what the served code answers: app.rating_view.published_scores and the detail route itself.
"Before" is the earlier rule, kept in this file. An alias listing answers as its canonical, so it is
listed too, with `answers_as`. A null answer means the route shows no overall tier.

Output: JSONL, one line per (listing, surface) that changes: server_id, name, url, surface,
answer_before, answer_after, rule, record. A duplicate has the rule duplicate_of_main, and main_rule is
the rule of the main listing that answers for it. A detail.* line has the rule detail_fields_disagreed when
verdict and risk_tier gave two answers before; critical_axes names the axes that read CRITICAL, if any.
tier_rule is always what the new tier itself rests on. The totals per rule go to stdout, with off_record: lines
whose new answer is not the tier their record states, and detail_fields_disagree: listings where verdict
and risk_tier differ, before and after. off_record and the "after" count must be 0.

Every line also carries page_tier: what the listing's public page shows today, read through the page's own
code (app.public_pages.load_public_view), never taken from the new answer. UNRATED is the page's word; the
score routes and the overall axis answer null for it. A line whose new answer is not page_tier has
off_page: true and is counted in off_page (must be 0).

critical_records: every listing with a public report, version floor or judge Critical decision is
checked, changed or not. One that does not answer CRITICAL on every surface is in `flagged`, with the reason.

The exit code is 1 when off_record, off_page, the "after" disagreements or the flagged records are not 0.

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
DERIVED = "detail.derived"
DISAGREED = "detail_fields_disagreed"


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


def _old_model_version(db, sid):
    """The detail route's earlier pick: newest scored_at, without the page's tie-break or version order."""
    from sqlalchemy import select

    from app.models import McpLlmAxisScore as Score
    from serving_model_allowlist import serving_model_allowlist
    q, allowed = select(Score.model_version).where(Score.server_id == sid), serving_model_allowlist()
    if allowed is not None:
        q = q.where(Score.model_version.in_(allowed))
    return db.execute(q.order_by(Score.scored_at.desc()).limit(1)).scalars().first()


def _old_risk_tier(labels) -> str:
    """The detail route's earlier risk_tier: any CRITICAL label, else the model's own overall label."""
    if "CRITICAL" in {v.upper() for v in labels.values()}:
        return "CRITICAL"
    overall = (labels.get("overall_risk") or "").upper()
    return overall if overall in ("HIGH", "MEDIUM", "LOW") else "UNKNOWN"


def old_detail(db, reg, rows) -> dict:
    """The detail route's three tier fields under the earlier rule."""
    import served_tier as S
    from app import rating_view as RV
    mv = _old_model_version(db, reg.server_id)
    if mv is None or S.is_hidden(reg.name, reg.description, reg.url, mv):
        return dict.fromkeys((TIER, VERDICT, AXIS, DERIVED))
    labels = {r.axis_name: r.label for r in rows if r.model_version == mv and r.label}
    tier = _old_risk_tier(labels)
    if RV.published(db, reg, labels, tier)[0] == RV.R.UNRATED:
        return {TIER: RV.R.UNRATED, VERDICT: RV.R.UNRATED, AXIS: None, DERIVED: RV.R.UNRATED}
    return {TIER: tier, VERDICT: reg.risk_tier, AXIS: labels.get("overall_risk"),
            DERIVED: S.gate(reg.url, reg.name, labels, source=reg.registry_source).get("published_overall_risk")}


def new_detail(db, sid) -> dict:
    from fastapi import HTTPException

    from verdict_axis_detail_api import get_verdict_axis_detail
    try:
        d = get_verdict_axis_detail(sid, db)
    except HTTPException:
        return dict.fromkeys((TIER, VERDICT, AXIS, DERIVED))
    axis = d.axes.get("overall_risk")
    return {TIER: d.risk_tier, VERDICT: d.verdict, AXIS: axis.label if axis else None,
            DERIVED: d.derived.published_overall_risk}


def page_tier(db, sid):
    """What the listing's public page shows now: its main listing's tier, UNRATED, or None."""
    from app import public_pages
    from app.identity import canonical_of
    view = public_pages.load_public_view(db, canonical_of(db, sid))
    if view is None or view["held_back"]:
        return None
    return "UNRATED" if view["status"] == "unrated" else view["tier"]


def is_page_answer(surface, answer, page) -> bool:
    """The score routes and the overall axis have no row at all for an Unrated server."""
    return answer == (None if page == "UNRATED" and surface in (SCORE, AXIS) else page)


def critical_record(db, reg):
    """None when this listing has no record that sets CRITICAL, else (answers, reason). answers is None when
    neither it nor the listing that answers was ever scored and the record needs a score (every record but a
    public report does); reason is None when every surface says CRITICAL."""
    from sqlalchemy import select

    from app import rating_view as RV
    from app.models import McpLlmAxisScore as Score
    from trust_gating_override import REPORTED_TIER, reported
    record = reported(reg.url)
    if record is None:
        return None
    main = RV.pool_safe_canonical(db, reg.server_id)
    rows = db.execute(select(Score).where(Score.server_id == main)).scalars().all()
    if not rows and record.get("kind") and db.execute(
            select(Score.id).where(Score.server_id == reg.server_id).limit(1)).first() is None:
        return None, None
    answers = {SCORE: _overall(RV.published_scores(db, main, newest_per_axis(rows))[0]), **new_detail(db, main)}
    if set(answers.values()) == {REPORTED_TIER}:
        return answers, None
    if main != reg.server_id:
        return answers, "main_listing_answers"
    if RV.tier_hidden(db, main):
        return answers, "held_back"
    return answers, "no_overall_label" if _overall(newest_per_axis(rows)) is None else "not_critical"


def surely_same(reg, rows, others=()) -> bool:
    """True only when no surface can change, decided without a query: one label everywhere, no record
    (others: those on the server's other listings), no CRITICAL axis beside a lower tier, and enough answered axes that the Unrated rule cannot apply
    whatever our own checks found."""
    import rating_evidence as R
    import served_tier as S
    from serving_version_order import serving_version_order
    if others or serving_version_order() or len({r.model_version for r in rows}) != 1:
        return False
    labels = {r.axis_name: r.label for r in rows if r.label}
    gate = S.gate(reg.url, reg.name, labels, source=reg.registry_source)
    tier = S.published_tier(reg.url, reg.name, labels, gate)
    if not tier or gate["report"] or not (tier == labels.get("overall_risk") == reg.risk_tier):
        return False
    if tier != "CRITICAL" and "CRITICAL" in {v.upper() for v in labels.values()}:
        return False
    return not (R.enabled() and tier in R.WITHHOLDABLE and any(
        R.assess(labels, reg.description, reg.name, kind)["too_thin"] for kind in R.KIND_PHRASES))


def changes_for(db, reg, rows) -> tuple:
    """([(surface, before, after, rule, record, extra)], (verdict and risk_tier differed before, after))
    for one listing answered as itself."""
    from app import rating_view as RV
    picked = newest_per_axis(rows)
    before = {SCORE: _overall(RV.shown_scores(db, picked)), **old_detail(db, reg, rows)}
    after = {SCORE: _overall(RV.published_scores(db, reg.server_id, picked)[0]), **new_detail(db, reg.server_id)}
    two = tuple(x[TIER] != x[VERDICT] for x in (before, after))
    if before == after:
        return [], two
    o = RV.published_overall(db, reg)
    report = o["gate"]["report"]
    record = {k: report[k] for k in RECORD_KEYS if k in report} if report else {}
    if o["rule"] == "publisher_cap":
        record = {"trust_basis": o["gate"]["trust_basis"], "model_tier": o["gate"]["original_overall_risk"]}
    critical = sorted({r.axis_name for r in rows if r.axis_name != "overall_risk"
                       and (r.label or "").upper() == "CRITICAL" and r.model_version == _old_model_version(
                           db, reg.server_id)})
    return [(s, before[s], after[s], DISAGREED if two[0] and s != SCORE else o["rule"], record,
             {"tier_rule": o["rule"], **({"critical_axes": critical} if critical and s != SCORE else {})})
            for s in before if before[s] != after[s]], two


def off_record(after, rule, record) -> bool:
    """The new answer is not the tier the record states."""
    from trust_gating_override import CAP_TIER, REPORTED_TIER
    want = {"public_report": REPORTED_TIER, "version_floor": REPORTED_TIER, "own_review": REPORTED_TIER,
            "decided_tier": record.get("tier"), "publisher_cap": CAP_TIER}
    return rule in want and after != want[rule]


def run(db, write, batch: int = 1000, progress=None) -> dict:
    from sqlalchemy import select

    from app import rating_view as RV
    from app.identity import canonical_map, enabled
    from app.models import McpLlmAxisScore as Score, McpServerRegistry as Reg, ServerIdentity as Ident
    import served_tier as S
    from trust_gating_override import reported

    seen, scored, off, last, changed = 0, 0, 0, "", {}
    listings, per_rule, moves = set(), collections.Counter(), collections.Counter()
    disagree = collections.Counter(before=0, after=0)
    off_page, records = 0, {"checked": 0, "not_scored": 0, "flagged": []}

    def emit(reg, found, two, answers_as=None):
        nonlocal off, off_page
        disagree.update(when for when, differs in zip(("before", "after"), two) if differs)
        if found:
            listings.add(reg.server_id)
            page = page_tier(db, reg.server_id)
        for surface, before, after, rule, record, extra in found:
            shown_rule = "duplicate_of_main" if answers_as else rule
            per_rule[f"{surface}|{shown_rule}"] += 1
            moves[f"{surface}|{before}->{after}"] += 1
            off += off_record(after, extra["tier_rule"], record)
            wrong = not is_page_answer(surface, after, page)
            off_page += wrong
            write({"server_id": reg.server_id, "name": reg.name, "url": reg.url, "surface": surface,
                   "answer_before": before, "answer_after": after, "page_tier": page, "rule": shown_rule,
                   "record": record, **extra, **({"off_page": True} if wrong else {}),
                   **({"answers_as": answers_as, "main_rule": rule} if answers_as else {})})

    while True:
        regs = db.execute(select(Reg).where(Reg.server_id > last).order_by(Reg.server_id)
                          .limit(batch)).scalars().all()
        if not regs:
            break
        last, ids = regs[-1].server_id, [r.server_id for r in regs]
        canon, scores, others = canonical_map(db, ids), collections.defaultdict(list), RV.other_records(db, ids)
        for r in db.execute(select(Score).where(Score.server_id.in_(ids))).scalars():
            scores[r.server_id].append(r)
        for reg in regs:
            seen += 1
            held_to = critical_record(db, reg)
            if held_to is not None:
                answers, reason = held_to
                records["not_scored" if answers is None else "checked"] += 1
                if reason:
                    records["flagged"].append({"server_id": reg.server_id, "name": reg.name, "url": reg.url,
                                               "reason": reason, "answers": answers,
                                               "page_tier": page_tier(db, reg.server_id)})
            rows = scores.get(reg.server_id, [])
            if not rows and not others.get(reg.server_id) and reported(reg.url) is None:
                continue                                   # no score and no record: no tier, before or after
            scored += bool(rows)
            if rows and surely_same(reg, rows, others.get(reg.server_id, ())):
                continue
            if canon[reg.server_id] != reg.server_id and not (
                    S.held_back(reg.name, reg.description, reg.url)
                    and RV.pool_safe_canonical(db, reg.server_id) == reg.server_id):
                continue                                   # answered by its canonical: see below
            found, two = changes_for(db, reg, rows)
            if found or any(two):
                changed[reg.server_id] = found, two
                emit(reg, found, two)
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
                emit(reg, *changed[main_id], main_id)
        db.rollback()
        db.expunge_all()
    return {"listings_read": seen, "listings_scored": scored, "listings_changed": len(listings),
            "changes_per_surface_and_rule": dict(sorted(per_rule.items())),
            "moves": dict(sorted(moves.items())), "off_record": off, "off_page": off_page,
            "critical_records": records,
            "detail_fields_disagree": dict(disagree),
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
    return 1 if (totals["off_record"] or totals["off_page"] or totals["detail_fields_disagree"]["after"]
                 or totals["critical_records"]["flagged"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
