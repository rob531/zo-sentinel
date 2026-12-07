# deps: sqlalchemy
"""axis_escalation_audit_report.py -- audits how often the LLM axis model escalates.

Answers the operator question "which axes push rows into human review, and to
what?". Two layers:
  * pure layer -- summarise(rows) takes axis-score rows as plain dicts and
    touches nothing else (no DB, no network, no writes).
  * data seam -- build_axis_escalation_report(session) reads the REAL app table
    through the REAL app session (app.db.get_session / app.models.McpLlmAxisScore)
    and hands the rows to the pure layer.

Read-only: no writes, no network, no import-time side effects.
"""
from __future__ import annotations

import argparse
import json
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")

TOP_LIMIT = 25


# ---------------------------------------------------------------- pure layer

def _rate(escalated: int, rows: int) -> float:
    if rows <= 0:
        return 0.0
    return round(escalated / rows, 6)


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise escalation behaviour over axis-score rows.

    rows: dicts with keys server_id, axis_name, label, label_index, p_top,
    p_critical, p_danger, escalated, escalated_to, decision_rule_version,
    model_version, scored_at. Rows whose axis_name is not one of the 7 known
    axes are ignored.

    Returns {"total_rows", "escalated_rows", "escalation_rate", "by_axis",
    "by_model_version", "top_escalated_servers"}.
    """
    total_rows = 0
    escalated_rows = 0

    axis_stats: Dict[str, Dict[str, Any]] = {
        axis: {"rows": 0, "escalated": 0, "escalated_to_counts": {}}
        for axis in AXES
    }
    model_stats: Dict[str, Dict[str, int]] = {}
    top: List[Dict[str, Any]] = []

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        axis = str(row.get("axis_name") or "").strip()
        if axis not in axis_stats:
            continue  # only the 7 legal axes are reportable
        total_rows += 1

        bucket = axis_stats[axis]
        bucket["rows"] += 1

        model_version = str(row.get("model_version") or "unknown")
        mv = model_stats.setdefault(model_version, {"rows": 0, "escalated": 0})
        mv["rows"] += 1

        if row.get("escalated"):
            escalated_rows += 1
            bucket["escalated"] += 1
            mv["escalated"] += 1
            target = str(row.get("escalated_to") or "unknown")
            counts = bucket["escalated_to_counts"]
            counts[target] = counts.get(target, 0) + 1
            p_critical = row.get("p_critical")
            top.append({
                "server_id": str(row.get("server_id") or ""),
                "axis_name": axis,
                "escalated_to": str(row.get("escalated_to") or "unknown"),
                "p_critical": float(p_critical) if p_critical is not None else 0.0,
            })

    by_axis: List[Dict[str, Any]] = []
    for axis in AXES:
        bucket = axis_stats[axis]
        by_axis.append({
            "axis_name": axis,
            "rows": bucket["rows"],
            "escalated": bucket["escalated"],
            "escalation_rate": _rate(bucket["escalated"], bucket["rows"]),
            "escalated_to_counts": dict(sorted(bucket["escalated_to_counts"].items())),
        })

    top.sort(key=lambda e: (-e["p_critical"], e["server_id"], e["axis_name"]))

    return {
        "total_rows": total_rows,
        "escalated_rows": escalated_rows,
        "escalation_rate": _rate(escalated_rows, total_rows),
        "by_axis": by_axis,
        "by_model_version": {mv: model_stats[mv] for mv in sorted(model_stats)},
        "top_escalated_servers": top[:TOP_LIMIT],
    }


# --------------------------------------------------------------- data seam

def load_escalation_rows(db: Session,
                         model_version: Optional[str] = None) -> List[Dict[str, Any]]:
    """Read the REAL axis-score rows (read-only SELECT) from mcp_llm_axis_scores."""
    stmt = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.label_index,
        McpLlmAxisScore.p_top,
        McpLlmAxisScore.p_critical,
        McpLlmAxisScore.p_danger,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
        McpLlmAxisScore.decision_rule_version,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.scored_at,
    ).where(McpLlmAxisScore.axis_name.in_(AXES))
    if model_version:
        stmt = stmt.where(McpLlmAxisScore.model_version == model_version)
    return [
        {
            "server_id": server_id,
            "axis_name": axis_name,
            "label": label,
            "label_index": label_index,
            "p_top": p_top,
            "p_critical": p_critical,
            "p_danger": p_danger,
            "escalated": escalated,
            "escalated_to": escalated_to,
            "decision_rule_version": decision_rule_version,
            "model_version": model_version,
            "scored_at": scored_at,
        }
        for (server_id, axis_name, label, label_index, p_top, p_critical, p_danger,
             escalated, escalated_to, decision_rule_version, model_version,
             scored_at) in db.execute(stmt).all()
    ]


def build_axis_escalation_report(session: Session,
                                  model_version: Optional[str] = None) -> Dict[str, Any]:
    """Build the escalation-audit report from the REAL app table via `session`."""
    return summarise(load_escalation_rows(session, model_version=model_version))


# ------------------------------------------------------------------- CLI

def _self_test() -> int:
    def row(sid: str, axis: str, escalated: bool = False,
            escalated_to: Optional[str] = None, p_critical: Optional[float] = None,
            mv: str = "v3.0_40974559") -> Dict[str, Any]:
        return {
            "server_id": sid, "axis_name": axis, "label": "HIGH",
            "label_index": 3, "p_top": 0.9, "p_critical": p_critical,
            "p_danger": 0.5, "escalated": escalated, "escalated_to": escalated_to,
            "decision_rule_version": "v3", "model_version": mv,
            "scored_at": "2026-01-01T00:00:00+00:00",
        }

    # 1) all-clean set -> escalation_rate 0.0
    clean = [row("s1", ax) for ax in AXES] + [row("s2", "overall_risk")]
    rep = summarise(clean)
    assert rep["total_rows"] == 8, rep
    assert rep["escalated_rows"] == 0, rep
    assert rep["escalation_rate"] == 0.0, rep
    assert len(rep["by_axis"]) == 7, rep
    overall = next(e for e in rep["by_axis"] if e["axis_name"] == "overall_risk")
    assert overall["rows"] == 2 and overall["escalated"] == 0, overall
    assert overall["escalated_to_counts"] == {}, overall
    assert rep["top_escalated_servers"] == [], rep
    assert rep["by_model_version"] == {"v3.0_40974559": {"rows": 8, "escalated": 0}}, rep

    # 2) fully-escalated set -> escalation_rate 1.0
    full = [row("s1", ax, True, "CRITICAL") for ax in AXES]
    rep2 = summarise(full)
    assert rep2["total_rows"] == 7, rep2
    assert rep2["escalated_rows"] == 7, rep2
    assert rep2["escalation_rate"] == 1.0, rep2
    assert all(e["escalation_rate"] == 1.0 for e in rep2["by_axis"]), rep2
    assert all(e["escalated_to_counts"] == {"CRITICAL": 1} for e in rep2["by_axis"]), rep2

    # 3) mixed set -> per-axis counts, rate maths, escalated_to_counts
    mixed = [
        row("s1", "overall_risk", True, "HIGH", 0.80),
        row("s1", "auth_strength", True, "CRITICAL", 0.95),
        row("s2", "overall_risk", False),
        row("s2", "auth_strength", True, "HIGH", 0.60),
        row("s3", "network_egress", True, None, 0.10),
        row("s3", "not_an_axis", True, "HIGH", 0.99),
    ]
    rep3 = summarise(mixed)
    assert rep3["total_rows"] == 5, rep3           # the illegal axis is ignored
    assert rep3["escalated_rows"] == 4, rep3
    assert abs(rep3["escalation_rate"] - 0.8) < 1e-9, rep3
    ov = next(e for e in rep3["by_axis"] if e["axis_name"] == "overall_risk")
    assert (ov["rows"], ov["escalated"], ov["escalation_rate"]) == (2, 1, 0.5), ov
    au = next(e for e in rep3["by_axis"] if e["axis_name"] == "auth_strength")
    assert (au["rows"], au["escalated"], au["escalation_rate"]) == (2, 2, 1.0), au
    assert au["escalated_to_counts"] == {"CRITICAL": 1, "HIGH": 1}, au
    ne = next(e for e in rep3["by_axis"] if e["axis_name"] == "network_egress")
    assert ne["escalated_to_counts"] == {"unknown": 1}, ne
    assert rep3["by_model_version"] == {"v3.0_40974559": {"rows": 5, "escalated": 4}}, rep3
    assert [e["axis_name"] for e in rep3["top_escalated_servers"]] == \
        ["auth_strength", "overall_risk", "auth_strength", "network_egress"], rep3
    assert rep3["top_escalated_servers"][0]["p_critical"] == 0.95, rep3

    # 4) 25-entry cap on the top list
    many = [row(f"s{i}", "overall_risk", True, "HIGH", 1.0 - i / 100.0)
            for i in range(40)]
    rep4 = summarise(many)
    assert rep4["escalated_rows"] == 40, rep4
    assert len(rep4["top_escalated_servers"]) == TOP_LIMIT, rep4
    pc = [e["p_critical"] for e in rep4["top_escalated_servers"]]
    assert pc == sorted(pc, reverse=True), rep4

    # 5) empty input
    rep5 = summarise([])
    assert rep5["total_rows"] == 0 and rep5["escalated_rows"] == 0, rep5
    assert rep5["escalation_rate"] == 0.0, rep5
    assert rep5["top_escalated_servers"] == [], rep5

    # 6) DB seam over the REAL app model (in-memory sqlite only for the test)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        s.add(McpLlmAxisScore(id=1, server_id="srv1", axis_name="overall_risk",
                              label="HIGH", model_version="v3.0_40974559"))
        s.add(McpLlmAxisScore(id=2, server_id="srv1", axis_name="auth_strength",
                              label="WEAK", model_version="v3.0_40974559"))
        s.commit()
        db_rep = build_axis_escalation_report(s)
        assert db_rep["total_rows"] == 2, db_rep
        assert db_rep["escalated_rows"] == 0, db_rep
        assert db_rep["escalation_rate"] == 0.0, db_rep
        assert db_rep["by_model_version"] == \
            {"v3.0_40974559": {"rows": 2, "escalated": 0}}, db_rep
    finally:
        s.close()

    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Axis escalation audit report")
    parser.add_argument("--db", action="store_true",
                        help="read the real mcp_llm_axis_scores rows via app.db.get_session")
    parser.add_argument("--model-version", default=None,
                        help="restrict to a single model_version")
    parser.add_argument("--self-test", action="store_true",
                        help="run the built-in self-test")
    args = parser.parse_args(argv)

    if args.db:
        gen = get_session()
        db = next(gen)
        try:
            report = build_axis_escalation_report(db, model_version=args.model_version)
        finally:
            try:
                next(gen)
            except StopIteration:
                pass
            gen.close()
        print(json.dumps(report, indent=2, sort_keys=False, default=str))
        return 0

    return _self_test()


if __name__ == "__main__":
    raise SystemExit(main())
