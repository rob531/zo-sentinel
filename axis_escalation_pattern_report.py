#!/usr/bin/env python3
# deps: sqlalchemy
"""axis_escalation_pattern_report.py -- how the SFT model escalates axis scores.

A standalone (no HTTP route) report generator: it summarises which of the 7 risk
axes drive escalation and into which target tier, so analysts can spot the axes
that push servers up a tier.

Two layers:
  * build_axis_escalation_pattern_report(rows) -- PURE. Takes the row list
    described below and returns the aggregate dict. No I/O, no side effects.
  * load_axis_escalation_rows(session) / build_report(session) -- reads the REAL
    app data layer (app.db.get_session / app.models.McpLlmAxisScore) and hands
    the rows to the pure builder.

Read-only: no writes, no network calls, no duckdb.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")

UNKNOWN_AXIS = "unknown"
UNKNOWN_TARGET = "unknown"


# --------------------------------------------------------------------------- #
# pure layer
# --------------------------------------------------------------------------- #
def _rate(escalated: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(escalated / total, 4)


def build_axis_escalation_pattern_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise escalation behaviour across axis-score rows.

    Each row is a mapping with optional keys:
        axis_name (str), p_top (float), escalated (bool),
        escalated_to (str | None), scored_at (str | None)

    Tolerated: missing axis_name -> "unknown"; missing/blank escalated -> False.

    Returns:
        {"total": int, "escalated": int, "rate": float,
         "by_axis": {axis: {"total": int, "escalated": int, "rate": float,
                            "targets": {target: count}}},
         "top_targets": [{"target": str, "count": int}]}
    """
    if rows is None:
        rows = []
    if isinstance(rows, dict):  # a single row supplied as a mapping
        rows = [rows]

    total = 0
    escalated_total = 0
    per_axis: Dict[str, Dict[str, Any]] = {}
    target_counts: Counter = Counter()

    for row in rows:
        if not isinstance(row, dict):
            continue
        total += 1

        axis = row.get("axis_name")
        axis = str(axis).strip() if axis is not None else ""
        if not axis:
            axis = UNKNOWN_AXIS

        escalated = bool(row.get("escalated"))

        bucket = per_axis.setdefault(axis, {
            "total": 0, "escalated": 0, "targets": Counter(),
        })
        bucket["total"] += 1

        if escalated:
            escalated_total += 1
            bucket["escalated"] += 1
            target = row.get("escalated_to")
            target = str(target).strip() if target is not None else ""
            if not target:
                target = UNKNOWN_TARGET
            bucket["targets"][target] += 1
            target_counts[target] += 1

    by_axis: Dict[str, Dict[str, Any]] = {}
    for axis in sorted(per_axis):
        bucket = per_axis[axis]
        by_axis[axis] = {
            "total": bucket["total"],
            "escalated": bucket["escalated"],
            "rate": _rate(bucket["escalated"], bucket["total"]),
            "targets": {t: bucket["targets"][t] for t in sorted(bucket["targets"])},
        }

    top_targets = [{"target": t, "count": c} for t, c in
                    sorted(target_counts.items(), key=lambda kv: (-kv[1], kv[0]))]

    return {
        "total": total,
        "escalated": escalated_total,
        "rate": _rate(escalated_total, total),
        "by_axis": by_axis,
        "top_targets": top_targets,
    }


# --------------------------------------------------------------------------- #
# data layer (REAL app.db / app.models)
# --------------------------------------------------------------------------- #
@contextmanager
def _session_scope() -> Iterator[Session]:
    """Open a session from the REAL app dependency (app.db.get_session)."""
    provider = get_session()
    session = None
    try:
        if hasattr(provider, "__next__"):
            session = next(provider)
        elif hasattr(provider, "__enter__"):
            session = provider.__enter__()
        else:
            session = provider
        yield session
    finally:
        if session is not None and hasattr(session, "close"):
            session.close()
        if provider is not session and hasattr(provider, "close"):
            provider.close()


def load_axis_escalation_rows(session: Session,
                              model_version: Optional[str] = None) -> List[Dict[str, Any]]:
    """Read the axis-score rows the report needs from mcp_llm_axis_scores."""
    stmt = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.p_top,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
        McpLlmAxisScore.scored_at,
        McpLlmAxisScore.model_version,
    )
    if model_version:
        stmt = stmt.where(McpLlmAxisScore.model_version == model_version)
    rows = session.execute(stmt).all()
    out: List[Dict[str, Any]] = []
    for server_id, axis_name, p_top, escalated, escalated_to, scored_at, mv in rows:
        out.append({
            "server_id": server_id,
            "axis_name": axis_name,
            "p_top": p_top,
            "escalated": bool(escalated),
            "escalated_to": escalated_to,
            "scored_at": scored_at.isoformat() if scored_at is not None else None,
            "model_version": mv,
        })
    return out


def build_report(session: Optional[Session] = None,
                 model_version: Optional[str] = None) -> Dict[str, Any]:
    """Escalation-pattern report. When `session` is omitted a session is opened
    from the REAL app.db.get_session dependency."""
    if session is not None:
        rows = load_axis_escalation_rows(session, model_version=model_version)
        return build_axis_escalation_pattern_report(rows)
    with _session_scope() as s:
        rows = load_axis_escalation_rows(s, model_version=model_version)
        return build_axis_escalation_pattern_report(rows)


def main(argv: Optional[List[str]] = None,
         session: Optional[Session] = None) -> int:
    """CLI entry point: print the report as JSON. Returns a process exit code."""
    parser = argparse.ArgumentParser(description="Axis escalation pattern report")
    parser.add_argument("--model-version", default=None,
                        help="restrict to one model_version of mcp_llm_axis_scores")
    args = parser.parse_args(argv)
    try:
        report = build_report(session=session, model_version=args.model_version)
    except Exception as exc:
        print(f"axis_escalation_pattern_report: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    McpLlmAxisScore.__table__.create(bind=eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()

    # 6 rows, 3 axes, 4 escalations: overall_risk escalated 2x, CRITICAL target 3x.
    seed = (
        (1, "srv1", "overall_risk", "HIGH", True, "HIGH", 0.9),
        (2, "srv2", "overall_risk", "CRITICAL", True, "CRITICAL", 0.95),
        (3, "srv3", "overall_risk", "MEDIUM", False, None, 0.4),
        (4, "srv4", "auth_strength", "WEAK", True, "CRITICAL", 0.8),
        (5, "srv5", "auth_strength", "WEAK", True, "CRITICAL", 0.75),
        (6, "srv6", "data_sensitivity", "MODERATE", False, None, 0.3),
    )
    for _id, _sid, _axis, _label, _esc, _to, _p in seed:
        s.add(McpLlmAxisScore(id=_id, server_id=_sid, axis_name=_axis, label=_label,
                              escalated=_esc, escalated_to=_to, p_top=_p,
                              model_version="v3.0_40974559"))
    s.commit()

    app = FastAPI()

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session

    # ---- data layer: real rows read back from the REAL model ----
    db_rows = load_axis_escalation_rows(s)
    assert len(db_rows) == 6, db_rows
    report = build_axis_escalation_pattern_report(db_rows)

    assert report["total"] == 6, report
    assert report["escalated"] == 4, report
    assert report["rate"] == round(4 / 6, 4), report
    assert report["by_axis"]["overall_risk"]["escalated"] == 2, report
    assert report["by_axis"]["overall_risk"]["total"] == 3, report
    assert report["by_axis"]["overall_risk"]["rate"] == round(2 / 3, 4), report
    assert report["by_axis"]["overall_risk"]["targets"] == {"CRITICAL": 1, "HIGH": 1}, report
    assert report["by_axis"]["auth_strength"]["escalated"] == 2, report
    assert report["by_axis"]["auth_strength"]["targets"] == {"CRITICAL": 2}, report
    assert report["by_axis"]["data_sensitivity"]["escalated"] == 0, report
    assert report["top_targets"][0]["count"] == 3, report
    assert report["top_targets"][0]["target"] == "CRITICAL", report

    # ---- synthetic rows straight into the pure builder ----
    synthetic = [
        {"axis_name": "overall_risk", "p_top": 0.9, "escalated": True,
         "escalated_to": "HIGH", "scored_at": "2026-01-01T00:00:00"},
        {"axis_name": "overall_risk", "p_top": 0.8, "escalated": True,
         "escalated_to": "CRITICAL", "scored_at": "2026-01-01T00:00:00"},
        {"axis_name": "overall_risk", "p_top": 0.4},
        {"axis_name": "auth_strength", "p_top": 0.7, "escalated": True,
         "escalated_to": "CRITICAL", "scored_at": "2026-01-02T00:00:00"},
        {"axis_name": "auth_strength", "p_top": 0.6, "escalated": True,
         "escalated_to": "CRITICAL", "scored_at": "2026-01-02T00:00:00"},
        {"axis_name": "data_sensitivity", "p_top": 0.3},
    ]
    r2 = build_axis_escalation_pattern_report(synthetic)
    assert r2["total"] == 6, r2
    assert r2["escalated"] == 4, r2
    assert r2["rate"] == round(4 / 6, 4), r2
    assert r2["by_axis"]["overall_risk"]["escalated"] == 2, r2
    assert r2["top_targets"][0]["count"] == 3, r2

    # ---- edge cases: missing keys are tolerated ----
    r3 = build_axis_escalation_pattern_report([{}, {"escalated": False}])
    assert r3["total"] == 2, r3
    assert r3["escalated"] == 0, r3
    assert r3["rate"] == 0.0, r3
    assert r3["by_axis"]["unknown"]["total"] == 2, r3
    assert r3["top_targets"] == [], r3

    r4 = build_axis_escalation_pattern_report([])
    assert r4["total"] == 0 and r4["rate"] == 0.0 and r4["by_axis"] == {}, r4

    # ---- build_report() over the real session ----
    r5 = build_report(session=s)
    assert r5["total"] == 6 and r5["escalated"] == 4, r5
    r6 = build_report(session=s, model_version="v3.0_40974559")
    assert r6["total"] == 6, r6
    r7 = build_report(session=s, model_version="does_not_exist")
    assert r7["total"] == 0, r7

    # ---- CLI prints JSON and exits 0 ----
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main(["--model-version", "v3.0_40974559"], session=s)
    assert rc == 0, rc
    payload = json.loads(buf.getvalue())
    assert payload["total"] == 6, payload
    assert payload["top_targets"][0]["count"] == 3, payload

    s.close()
    print("PASS")
