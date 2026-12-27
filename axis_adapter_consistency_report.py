# deps: sqlalchemy
"""axis_adapter_consistency_report.py -- consistency audit of the LLM axis scoring
pipeline across mcp_llm_axis_scores and mcp_server_registry.

Standalone report generator (no HTTP route). Read-only: no writes, no network,
no import-time side effects. Data comes from the REAL app data layer
(app.db.get_session / app.models.McpLlmAxisScore + McpServerRegistry).

Two layers:
  * pure layer -- build_axis_adapter_consistency_report(source) where `source`
    is either a SQLAlchemy Session (read through the real models) or a callable
    returning synthetic rows.
  * summary layer -- run() reads the real tables through app.db.get_session and
    prints a human-readable summary.
"""
from __future__ import annotations

import argparse
import json
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

CANONICAL_AXES: Tuple[str, ...] = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

CANONICAL_TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

# Registry risk_tier vocabulary -> canonical tier.
_TIER_ALIASES: Dict[str, str] = {
    "LOW": "LOW",
    "MINIMAL": "LOW",
    "TRUSTED_GENERAL": "LOW",
    "TRUSTED_RESEARCH": "LOW",
    "MEDIUM": "MEDIUM",
    "CAUTION_LIMITED": "MEDIUM",
    "ENTERPRISE_CONTROLLED": "MEDIUM",
    "HIGH": "HIGH",
    "HIGH_RISK_ISOLATED": "HIGH",
    "CRITICAL": "CRITICAL",
}

# overall_risk p_top band edges: a HIGH p_top means the benign top class
# dominates (mirrors app/scoring_consumer_integration._compute_tier, where a
# larger p_top maps to the more trusted tier).
_BAND_EDGES = (0.33, 0.66)

AXIS_ROW_COLUMNS = (
    "server_id",
    "axis_name",
    "label",
    "label_index",
    "probs",
    "p_top",
    "escalated",
    "escalated_to",
    "decision_rule_version",
    "model_version",
    "adapter_sha256",
    "scored_at",
)


# ------------------------------------------------------------------ helpers

def _get(row: Any, key: str, default: Any = None) -> Any:
    """Read a field from a dict row or an ORM object without mutating it."""
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return num


def _band_tier(p_top: Optional[float]) -> Optional[str]:
    """Canonical tier derived from the overall_risk p_top band."""
    if p_top is None:
        return None
    if p_top >= _BAND_EDGES[1]:
        return "LOW"
    if p_top >= _BAND_EDGES[0]:
        return "MEDIUM"
    return "HIGH"


def _canonical_tier(tier: Any) -> Optional[str]:
    if tier is None:
        return None
    key = str(tier).strip().upper()
    if not key:
        return None
    return _TIER_ALIASES.get(key)


def _sort_key(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


# --------------------------------------------------------------- data seams

def _load_from_session(db: Session) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Read the REAL app tables with read-only SELECTs."""
    axis_stmt = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.label_index,
        McpLlmAxisScore.probs,
        McpLlmAxisScore.p_top,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
        McpLlmAxisScore.decision_rule_version,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.adapter_sha256,
        McpLlmAxisScore.scored_at,
    )
    axis_rows = [
        dict(zip(AXIS_ROW_COLUMNS, values)) for values in db.execute(axis_stmt).all()
    ]

    registry_stmt = select(
        McpServerRegistry.server_id,
        McpServerRegistry.risk_tier,
        McpServerRegistry.trust_score,
        McpServerRegistry.last_assessed,
    )
    registry_rows = [
        {"server_id": sid, "risk_tier": tier, "trust_score": trust, "last_assessed": seen}
        for sid, tier, trust, seen in db.execute(registry_stmt).all()
    ]
    return axis_rows, registry_rows


def _load_from_callable(source: Callable[[], Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Read rows from a callable.

    The callable may return a list of axis rows, or a dict with
    {"axis_rows": [...], "registry_rows": [...]}.
    """
    payload = source()
    if isinstance(payload, dict):
        axis_rows = payload.get("axis_rows") or payload.get("rows") or []
        registry_rows = payload.get("registry_rows") or payload.get("registry") or []
    else:
        axis_rows = payload or []
        registry_rows = []
    return list(axis_rows), list(registry_rows)


# ---------------------------------------------------------------- pure layer

def _build_from_rows(
    axis_rows: Sequence[Any],
    registry_rows: Sequence[Any],
) -> Dict[str, Any]:
    axes_seen = sorted({
        str(_get(row, "axis_name") or "").strip()
        for row in axis_rows
        if str(_get(row, "axis_name") or "").strip() in CANONICAL_AXES
    })
    missing_axes = [axis for axis in CANONICAL_AXES if axis not in axes_seen]

    # axis_name -> label -> set of label_index values
    index_map: Dict[str, Dict[str, set]] = {}
    for row in axis_rows:
        axis = str(_get(row, "axis_name") or "").strip()
        label = _get(row, "label")
        if not axis or label is None:
            continue
        label = str(label)
        idx = _get(row, "label_index")
        try:
            idx_val: Optional[int] = int(idx) if idx is not None else None
        except (TypeError, ValueError):
            idx_val = None
        index_map.setdefault(axis, {}).setdefault(label, set())
        if idx_val is not None:
            index_map[axis][label].add(idx_val)

    label_index_conflicts: List[Dict[str, Any]] = []
    duplicate_axis_labels: List[Dict[str, Any]] = []
    for axis in sorted(index_map):
        for label in sorted(index_map[axis]):
            indices = sorted(index_map[axis][label])
            if len(indices) > 1:
                for idx in indices:
                    label_index_conflicts.append(
                        {"axis_name": axis, "label": label, "label_index": idx}
                    )
                duplicate_axis_labels.append(
                    {"axis_name": axis, "label": label, "count": len(indices)}
                )

    escalated_to_mismatch = 0
    for row in axis_rows:
        value = _get(row, "escalated_to")
        if value is None:
            continue
        if str(value).strip().upper() not in CANONICAL_TIERS:
            escalated_to_mismatch += 1

    model_versions = sorted({
        str(_get(row, "model_version") or "").strip()
        for row in axis_rows
        if str(_get(row, "model_version") or "").strip()
    })

    # registry tier vs the tier derived from the overall_risk p_top band
    overall_by_server: Dict[str, Dict[str, Any]] = {}
    for row in axis_rows:
        if str(_get(row, "axis_name") or "").strip() != "overall_risk":
            continue
        sid = str(_get(row, "server_id") or "").strip()
        if not sid:
            continue
        key = (_sort_key(_get(row, "scored_at")), str(_get(row, "model_version") or ""))
        current = overall_by_server.get(sid)
        if current is None or key > current["_key"]:
            overall_by_server[sid] = {"p_top": _get(row, "p_top"), "_key": key}

    registry_tier_disagreements = 0
    for row in registry_rows:
        sid = str(_get(row, "server_id") or "").strip()
        if not sid or sid not in overall_by_server:
            continue
        registry_tier = _canonical_tier(_get(row, "risk_tier"))
        if registry_tier is None:
            continue
        derived_tier = _band_tier(_as_float(overall_by_server[sid]["p_top"]))
        if derived_tier is None:
            continue
        if registry_tier != derived_tier:
            registry_tier_disagreements += 1

    return {
        "axes_seen": axes_seen,
        "missing_axes": missing_axes,
        "label_index_conflicts": label_index_conflicts,
        "duplicate_axis_labels": duplicate_axis_labels,
        "escalated_to_mismatch": escalated_to_mismatch,
        "stale_model_versions": model_versions,
        "model_versions": model_versions,
        "registry_tier_disagreements": registry_tier_disagreements,
        "axis_rows_audited": len(axis_rows),
        "registry_rows_audited": len(registry_rows),
    }


def build_axis_adapter_consistency_report(db_session_or_callable: Any) -> Dict[str, Any]:
    """Audit consistency of the LLM axis scoring pipeline.

    `db_session_or_callable` is either a SQLAlchemy Session (read through the
    real app models) or a callable returning synthetic rows. Read-only: no
    writes, no network, no mutation of the supplied rows.
    """
    if callable(db_session_or_callable):
        axis_rows, registry_rows = _load_from_callable(db_session_or_callable)
    else:
        axis_rows, registry_rows = _load_from_session(db_session_or_callable)
    return _build_from_rows(axis_rows, registry_rows)


# ------------------------------------------------------------ summary layer

def format_summary(report: Dict[str, Any]) -> str:
    rep = report or {}
    lines = ["Axis / adapter consistency report", "=" * 34]
    lines.append("axes seen            : " + (", ".join(rep.get("axes_seen") or []) or "(none)"))
    lines.append("missing axes         : " + (", ".join(rep.get("missing_axes") or []) or "(none)"))
    lines.append("label index conflicts: " + str(len(rep.get("label_index_conflicts") or [])))
    lines.append("duplicate axis labels: " + str(len(rep.get("duplicate_axis_labels") or [])))
    lines.append("escalated_to mismatch: " + str(rep.get("escalated_to_mismatch", 0)))
    lines.append("model versions       : " + (", ".join(rep.get("stale_model_versions") or []) or "(none)"))
    lines.append("registry tier diffs  : " + str(rep.get("registry_tier_disagreements", 0)))
    lines.append("axis rows audited    : " + str(rep.get("axis_rows_audited", 0)))
    lines.append("registry rows audited: " + str(rep.get("registry_rows_audited", 0)))
    return "\n".join(lines)


def run() -> Dict[str, Any]:
    """Read the REAL tables via app.db.get_session and print the summary."""
    provider = get_session()
    session = next(provider)
    try:
        report = build_axis_adapter_consistency_report(session)
    finally:
        try:
            provider.close()
        except Exception:
            pass
    print(format_summary(report))
    return report


# ------------------------------------------------------------------ CLI

def _synthetic_rows() -> List[Dict[str, Any]]:
    """8 synthetic rows: the 7 canonical axes + one conflicting duplicate."""
    axes = [
        ("overall_risk", "HIGH", 3, 0.10),
        ("auth_strength", "STRONG", 0, 0.90),
        ("capability_breadth", "BROAD", 2, 0.40),
        ("data_sensitivity", "SENSITIVE", 2, 0.35),
        ("network_egress", "EXTERNAL", 2, 0.55),
        ("maintainer_trust", "ESTABLISHED", 0, 0.80),
        ("exploit_surface", "MODERATE", 1, 0.60),
    ]
    rows: List[Dict[str, Any]] = []
    for idx, (axis, label, label_index, p_top) in enumerate(axes, start=1):
        row: Dict[str, Any] = {
            "id": idx,
            "server_id": "srv1",
            "axis_name": axis,
            "label": label,
            "label_index": label_index,
            "p_top": p_top,
            "escalated": False,
            "model_version": "v3.0_40974559",
            "decision_rule_version": "rules-v1",
            "adapter_sha256": "a" * 64,
        }
        if axis == "auth_strength":
            row["escalated_to"] = "NOT_A_TIER"
        rows.append(row)
    # duplicate axis_name+label with a CONFLICTING label_index
    rows.append({
        "id": 8,
        "server_id": "srv2",
        "axis_name": "auth_strength",
        "label": "STRONG",
        "label_index": 2,
        "p_top": 0.70,
        "escalated": True,
        "escalated_to": "HIGH",
        "model_version": "v3.0_40974559",
        "decision_rule_version": "rules-v1",
        "adapter_sha256": "b" * 64,
    })
    return rows


def _synthetic_registry() -> List[Dict[str, Any]]:
    return [{"server_id": "srv1", "risk_tier": "MEDIUM", "trust_score": 0.5,
             "last_assessed": None}]


def _self_test() -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    # --- 1. the real app models over an in-memory SQLite session -------------
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = TS()
    try:
        for row in _synthetic_rows():
            session.add(McpLlmAxisScore(
                id=row["id"],
                server_id=row["server_id"],
                axis_name=row["axis_name"],
                label=row["label"],
                model_version=row["model_version"],
            ))
        session.add(McpServerRegistry(server_id="srv1", name="Example MCP",
                                      url="https://github.com/example/mcp",
                                      registry_source="github", risk_tier="HIGH"))
        session.commit()

        live = build_axis_adapter_consistency_report(session)
        assert live["missing_axes"] == [], live
        assert live["axes_seen"] == sorted(CANONICAL_AXES), live
        assert live["model_versions"], live
        assert live["stale_model_versions"] == ["v3.0_40974559"], live
        assert live["axis_rows_audited"] == 8, live
        assert live["registry_rows_audited"] == 1, live
        json.dumps(live)
    finally:
        session.close()

    # --- 2. the pure layer over the synthetic rows --------------------------
    rows = _synthetic_rows()
    registry = _synthetic_registry()
    snapshot = json.dumps(rows, sort_keys=True, default=str)
    report = build_axis_adapter_consistency_report(
        lambda: {"axis_rows": rows, "registry_rows": registry}
    )
    assert report["missing_axes"] == [], report
    assert report["axes_seen"] == sorted(CANONICAL_AXES), report
    assert report["escalated_to_mismatch"] == 1, report
    assert report["model_versions"], report
    assert report["stale_model_versions"] == ["v3.0_40974559"], report
    assert {"axis_name": "auth_strength", "label": "STRONG", "count": 2} \
        in report["duplicate_axis_labels"], report
    assert report["label_index_conflicts"], report
    assert report["registry_tier_disagreements"] == 1, report
    assert json.dumps(rows, sort_keys=True, default=str) == snapshot, "input rows mutated"

    # --- 3. edge case: empty input -> empty report, no crash ---------------
    empty = build_axis_adapter_consistency_report(lambda: [])
    assert empty["axes_seen"] == [] and empty["missing_axes"] == list(CANONICAL_AXES), empty
    assert empty["escalated_to_mismatch"] == 0 and empty["registry_tier_disagreements"] == 0, empty
    assert empty["duplicate_axis_labels"] == [] and empty["model_versions"] == [], empty

    assert "Axis / adapter consistency report" in format_summary(report)
    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Axis / adapter consistency report")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--self-test", action="store_true", help="run the built-in self-test")
    ap.add_argument("--live", action="store_true",
                    help="audit the real mcp_llm_axis_scores / mcp_server_registry tables")
    args = ap.parse_args(argv)

    if args.self_test or not args.live:
        return _self_test()

    report = run()
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
