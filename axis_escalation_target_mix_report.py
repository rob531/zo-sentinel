#!/usr/bin/env python3
# deps: sqlalchemy
"""axis_escalation_target_mix_report.py -- which axes escalate, and to what target.

A standalone (no HTTP route) report module. It mixes the axis escalation
decisions recorded by the SFT scoring model so the app surface can show which
axes get escalated and to what label.

Two layers:
  * summarize(rows) / build_report(rows) -- PURE. Takes the row list described
    below and returns the aggregate dict. Stdlib only, no I/O, no side effects,
    input rows are never mutated.
  * load_escalation_rows(session) / build_report_from_db(session) -- reads the
    REAL app data layer (app.db.get_session / app.models.McpLlmAxisScore) and
    hands the rows to the pure builder.

Read-only: no DB writes, no network calls, no duckdb.
"""
from __future__ import annotations

import argparse
import json
import sys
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
MAX_TOP_TARGETS = 5


# --------------------------------------------------------------------------- #
# pure layer
# --------------------------------------------------------------------------- #
def _rate(escalated: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(escalated / total, 4)


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise the escalation mix across axis-score rows.

    Each row is a mapping with the keys:
        axis_name (str), escalated (bool), escalated_to (str | None),
        p_critical (float), p_danger (float), p_top (float)

    Unknown axis names are passed through unchanged. Rows that are not mappings
    are skipped. The input list and its rows are never mutated.

    Returns:
        {"total": int, "escalated": int, "escalation_rate": float,
         "by_axis": {axis: {"count": int, "total": int, "escalated": int,
                            "rate": float, "targets": {target: count}}},
         "top_escalation_targets": [{"target": str, "count": int}, ...]}
    """
    if rows is None:
        rows = []
    if isinstance(rows, dict):  # a single row supplied as a mapping
        rows = [rows]

    total = 0
    escalated_total = 0
    per_axis: Dict[str, Dict[str, Any]] = {}
    target_counts: Dict[str, int] = {}

    for row in rows:
        if not isinstance(row, dict):
            continue
        total += 1

        axis = row.get("axis_name")
        axis = str(axis).strip() if axis is not None else ""
        if not axis:
            axis = UNKNOWN_AXIS

        bucket = per_axis.setdefault(axis, {"total": 0, "escalated": 0, "targets": {}})
        bucket["total"] += 1

        if bool(row.get("escalated")):
            escalated_total += 1
            bucket["escalated"] += 1
            target = row.get("escalated_to")
            target = str(target).strip() if target is not None else ""
            if not target:
                target = UNKNOWN_TARGET
            bucket["targets"][target] = bucket["targets"].get(target, 0) + 1
            target_counts[target] = target_counts.get(target, 0) + 1

    by_axis: Dict[str, Dict[str, Any]] = {}
    for axis in sorted(per_axis):
        bucket = per_axis[axis]
        by_axis[axis] = {
            "count": bucket["total"],
            "total": bucket["total"],
            "escalated": bucket["escalated"],
            "rate": _rate(bucket["escalated"], bucket["total"]),
            "targets": {t: bucket["targets"][t] for t in sorted(bucket["targets"])},
        }

    top_targets = [
        {"target": target, "count": count}
        for target, count in sorted(target_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ][:MAX_TOP_TARGETS]

    return {
        "total": total,
        "escalated": escalated_total,
        "escalation_rate": _rate(escalated_total, total),
        "by_axis": by_axis,
        "top_escalation_targets": top_targets,
    }


def build_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Public convenience wrapper around summarize(): same shape, same rules."""
    return summarize(rows)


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


def load_escalation_rows(session: Session,
                         model_version: Optional[str] = None) -> List[Dict[str, Any]]:
    """Read the axis-score rows the report needs from mcp_llm_axis_scores."""
    stmt = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
        McpLlmAxisScore.p_critical,
        McpLlmAxisScore.p_danger,
        McpLlmAxisScore.p_top,
    )
    if model_version:
        stmt = stmt.where(McpLlmAxisScore.model_version == model_version)
    rows = session.execute(stmt).all()
    out: List[Dict[str, Any]] = []
    for axis_name, escalated, escalated_to, p_critical, p_danger, p_top in rows:
        out.append({
            "axis_name": axis_name,
            "escalated": bool(escalated),
            "escalated_to": escalated_to,
            "p_critical": p_critical,
            "p_danger": p_danger,
            "p_top": p_top,
        })
    return out


def build_report_from_db(session: Optional[Session] = None,
                         model_version: Optional[str] = None) -> Dict[str, Any]:
    """Read the REAL rows and summarise them. When `session` is omitted a session
    is opened from the REAL app.db.get_session dependency."""
    if session is not None:
        return build_report(load_escalation_rows(session, model_version=model_version))
    with _session_scope() as s:
        return build_report(load_escalation_rows(s, model_version=model_version))


def main(argv: Optional[List[str]] = None,
         session: Optional[Session] = None) -> int:
    """CLI entry point: print the report as JSON. Returns a process exit code."""
    parser = argparse.ArgumentParser(description="Axis escalation target mix report")
    parser.add_argument("--model-version", default=None,
                        help="restrict to one model_version of mcp_llm_axis_scores")
    args = parser.parse_args(argv)
    try:
        report = build_report_from_db(session=session, model_version=args.model_version)
    except Exception as exc:
        print(f"axis_escalation_target_mix_report: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    McpLlmAxisScore.__table__.create(bind=eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()

    # ---- acceptance: 4 synthetic rows -------------------------------------
    rows = [
        {"axis_name": "auth_strength", "escalated": True, "escalated_to": "CRITICAL",
         "p_critical": 0.9, "p_danger": 0.8, "p_top": 0.9},
        {"axis_name": "auth_strength", "escalated": True, "escalated_to": "CRITICAL",
         "p_critical": 0.85, "p_danger": 0.7, "p_top": 0.85},
        {"axis_name": "capability_breadth", "escalated": False, "escalated_to": None,
         "p_critical": 0.1, "p_danger": 0.2, "p_top": 0.3},
        {"axis_name": "auth_strength", "escalated": False, "escalated_to": None,
         "p_critical": 0.2, "p_danger": 0.1, "p_top": 0.25},
    ]
    snapshot = [dict(r) for r in rows]
    rep = summarize(rows)
    assert rep["total"] == 4, rep
    assert rep["escalated"] == 2, rep
    assert rep["escalation_rate"] == 0.5, rep
    assert rep["by_axis"]["auth_strength"]["count"] == 3, rep
    assert rep["by_axis"]["auth_strength"]["escalated"] == 2, rep
    assert rep["by_axis"]["auth_strength"]["targets"] == {"CRITICAL": 2}, rep
    assert rep["by_axis"]["capability_breadth"]["count"] == 1, rep
    assert rep["by_axis"]["capability_breadth"]["escalated"] == 0, rep
    assert rep["top_escalation_targets"][0] == {"target": "CRITICAL", "count": 2}, rep
    assert summarize([])["total"] == 0, rep
    assert summarize([])["escalation_rate"] == 0.0, rep
    assert summarize([])["by_axis"] == {}, rep
    assert summarize([])["top_escalation_targets"] == [], rep
    # the input rows were not mutated
    assert rows == snapshot, "summarize must not mutate its input"
    # build_report returns the same shape
    assert build_report(rows) == rep, rep

    # ---- edge cases -------------------------------------------------------
    unknown_axis = summarize([{"axis_name": "not_an_axis", "escalated": True,
                               "escalated_to": "HIGH"}])
    assert "not_an_axis" in unknown_axis["by_axis"], unknown_axis
    blank_target = summarize([{"axis_name": "overall_risk", "escalated": True,
                               "escalated_to": None}])
    assert blank_target["by_axis"]["overall_risk"]["targets"] == {"unknown": 1}, blank_target
    missing_keys = summarize([{}])
    assert missing_keys["total"] == 1 and missing_keys["escalated"] == 0, missing_keys
    assert missing_keys["by_axis"]["unknown"]["count"] == 1, missing_keys

    # ---- data layer: REAL rows read back from the REAL model --------------
    seed = (
        (1, "srv1", "auth_strength", "WEAK", True, "CRITICAL"),
        (2, "srv2", "auth_strength", "STRONG", False, None),
        (3, "srv3", "overall_risk", "HIGH", True, "HIGH"),
    )
    for _id, _sid, _axis, _label, _esc, _to in seed:
        s.add(McpLlmAxisScore(id=_id, server_id=_sid, axis_name=_axis, label=_label,
                              escalated=_esc, escalated_to=_to,
                              model_version="v3.0_40974559"))
    s.commit()

    db_rows = load_escalation_rows(s)
    assert len(db_rows) == 3, db_rows
    assert set(db_rows[0].keys()) == {"axis_name", "escalated", "escalated_to",
                                      "p_critical", "p_danger", "p_top"}, db_rows
    db_rep = build_report(db_rows)
    assert db_rep["total"] == 3, db_rep
    assert db_rep["escalated"] == 2, db_rep
    assert db_rep["by_axis"]["auth_strength"]["count"] == 2, db_rep
    assert db_rep["by_axis"]["auth_strength"]["targets"] == {"CRITICAL": 1}, db_rep
    assert db_rep["top_escalation_targets"][0] == {"target": "CRITICAL", "count": 1}, db_rep

    scoped = build_report_from_db(session=s, model_version="v3.0_40974559")
    assert scoped["total"] == 3, scoped
    empty_scope = build_report_from_db(session=s, model_version="does_not_exist")
    assert empty_scope["total"] == 0, empty_scope

    # ---- CLI prints JSON and exits 0 --------------------------------------
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main(["--model-version", "v3.0_40974559"], session=s)
    assert rc == 0, rc
    payload = json.loads(buf.getvalue())
    assert payload["total"] == 3, payload

    s.close()
    print("PASS")
