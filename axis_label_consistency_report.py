# deps: sqlalchemy
"""axis_label_consistency_report.py -- label / label_index consistency audit for
mcp_llm_axis_scores.

Standalone report module (no HTTP route). Read-only: no writes, no network, no
import-time side effects.

  * pure layer  -- build_report(rows) takes the rows selected from
    mcp_llm_axis_scores (axis_name, label, label_index, decision_rule_version,
    model_version, scored_at) and returns the audit dict.
  * summary layer -- run() reads the REAL table through app.db.get_session /
    app.models.McpLlmAxisScore, prints the rendered report and returns the dict.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

VALID_AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

AXIS_ROW_COLUMNS = (
    "axis_name",
    "label",
    "label_index",
    "decision_rule_version",
    "model_version",
    "scored_at",
)


def _get(row: Any, key: str, default: Any = None) -> Any:
    """Read a field from a dict row or an ORM object without mutating it."""
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _as_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_report(rows: Sequence[Any]) -> Dict[str, Any]:
    """Audit label / label_index consistency over the given axis-score rows.

    `rows` may be dicts (as returned by the SELECT below) or ORM objects.
    Read-only: the supplied rows are never mutated.
    """
    rows = list(rows or [])

    axis_names: List[str] = []
    unknown_axis_names: List[str] = []
    label_index_conflicts: List[Dict[str, Any]] = []
    label_aliases: List[Dict[str, Any]] = []
    per_axis_label_counts: Dict[str, Dict[str, int]] = {}
    model_versions: List[str] = []

    seen_axes = set()
    unknown_axes = set()
    seen_models = set()
    # (axis_name, label_index) -> set of labels
    index_labels: Dict[Any, set] = {}
    # (axis_name, label) -> set of label_index values
    label_indices: Dict[Any, set] = {}
    counts: Dict[str, Dict[str, int]] = {}

    for row in rows:
        axis = str(_get(row, "axis_name") or "").strip()
        label_raw = _get(row, "label")
        label = str(label_raw).strip() if label_raw is not None else None
        idx = _as_int(_get(row, "label_index"))
        model_version = str(_get(row, "model_version") or "").strip()

        if axis:
            if axis not in seen_axes:
                seen_axes.add(axis)
            if axis not in VALID_AXIS_NAMES:
                unknown_axes.add(axis)

        if model_version and model_version not in seen_models:
            seen_models.add(model_version)

        if axis and label:
            bucket = counts.setdefault(axis, {})
            bucket[label] = bucket.get(label, 0) + 1

        if axis and label and idx is not None:
            index_labels.setdefault((axis, idx), set()).add(label)
            label_indices.setdefault((axis, label), set()).add(idx)

    for (axis, idx), labels in index_labels.items():
        if len(labels) > 1:
            label_index_conflicts.append({
                "axis_name": axis,
                "label_index": idx,
                "labels": sorted(labels),
            })

    for (axis, label), indices in label_indices.items():
        if len(indices) > 1:
            for idx in sorted(indices):
                label_aliases.append({
                    "label": label,
                    "label_index": idx,
                    "axis_name": axis,
                })

    label_index_conflicts.sort(key=lambda c: (c["axis_name"], c["label_index"]))
    label_aliases.sort(key=lambda a: (a["axis_name"], a["label"], a["label_index"]))
    axis_names = sorted(seen_axes)
    unknown_axis_names = sorted(unknown_axes)
    per_axis_label_counts = {axis: dict(sorted(lbls.items()))
                             for axis, lbls in sorted(counts.items())}
    model_versions = sorted(seen_models)

    return {
        "total_rows": len(rows),
        "axis_names": axis_names,
        "unknown_axis_names": unknown_axis_names,
        "label_index_conflicts": label_index_conflicts,
        "label_aliases": label_aliases,
        "per_axis_label_counts": per_axis_label_counts,
        "model_versions": model_versions,
    }


def render_text(report: Dict[str, Any]) -> str:
    """Render the audit dict as a plain-text report, one section per key."""
    rep = report or {}
    lines = ["Axis label consistency report", "=" * 30]

    lines.append("total_rows")
    lines.append("  " + str(rep.get("total_rows", 0)))

    lines.append("axis_names")
    lines.append("  " + (", ".join(rep.get("axis_names") or []) or "(none)"))

    lines.append("unknown_axis_names")
    lines.append("  " + (", ".join(rep.get("unknown_axis_names") or []) or "(none)"))

    lines.append("label_index_conflicts")
    conflicts = rep.get("label_index_conflicts") or []
    if not conflicts:
        lines.append("  (none)")
    for c in conflicts:
        lines.append("  axis_name={axis_name} label_index={label_index} labels={labels}".format(
            axis_name=c.get("axis_name"), label_index=c.get("label_index"),
            labels=", ".join(c.get("labels") or [])))

    lines.append("label_aliases")
    aliases = rep.get("label_aliases") or []
    if not aliases:
        lines.append("  (none)")
    for a in aliases:
        lines.append("  label={label} label_index={label_index} axis_name={axis_name}".format(
            label=a.get("label"), label_index=a.get("label_index"),
            axis_name=a.get("axis_name")))

    lines.append("per_axis_label_counts")
    per_axis = rep.get("per_axis_label_counts") or {}
    if not per_axis:
        lines.append("  (none)")
    for axis, labels in per_axis.items():
        rendered = ", ".join("{0}={1}".format(lbl, cnt) for lbl, cnt in labels.items())
        lines.append("  {0}: {1}".format(axis, rendered or "(none)"))

    lines.append("model_versions")
    lines.append("  " + (", ".join(rep.get("model_versions") or []) or "(none)"))

    return "\n".join(lines)


def _load_rows(db: Session, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read the REAL mcp_llm_axis_scores rows (read-only SELECT)."""
    stmt = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.label_index,
        McpLlmAxisScore.decision_rule_version,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.scored_at,
    )
    if limit is not None:
        stmt = stmt.limit(int(limit))
    return [dict(zip(AXIS_ROW_COLUMNS, values)) for values in db.execute(stmt).all()]


def run(db_session: Optional[Session] = None, limit: Optional[int] = None) -> Dict[str, Any]:
    """Build the report from the real table, print it and return the dict.

    With no session supplied, the REAL app.db.get_session dependency is used.
    """
    if db_session is not None:
        report = build_report(_load_rows(db_session, limit))
        print(render_text(report))
        return report

    provider = get_session()
    session = next(provider)
    try:
        report = build_report(_load_rows(session, limit))
    finally:
        try:
            provider.close()
        except Exception:
            pass
    print(render_text(report))
    return report


def _synthetic_rows() -> List[Dict[str, Any]]:
    """4 rows: a label_index conflict, an invalid axis name and one valid row."""
    return [
        {"axis_name": "auth_strength", "label": "STRONG", "label_index": 1,
         "decision_rule_version": "rules-v1", "model_version": "v3.0_40974559",
         "scored_at": "2026-01-01T00:00:00+00:00"},
        {"axis_name": "auth_strength", "label": "WEAK", "label_index": 1,
         "decision_rule_version": "rules-v1", "model_version": "v3.0_40974559",
         "scored_at": "2026-01-01T00:00:01+00:00"},
        {"axis_name": "mystery_axis", "label": "ODD", "label_index": 2,
         "decision_rule_version": "rules-v1", "model_version": "v3.0_40974559",
         "scored_at": "2026-01-01T00:00:02+00:00"},
        {"axis_name": "overall_risk", "label": "HIGH", "label_index": 3,
         "decision_rule_version": "rules-v1", "model_version": "v3.0_40974559",
         "scored_at": "2026-01-01T00:00:03+00:00"},
    ]


def _self_test() -> int:
    # --- 1. pure layer over the synthetic rows ------------------------------
    rows = _synthetic_rows()
    snapshot = json.dumps(rows, sort_keys=True, default=str)
    report = build_report(rows)
    assert report["unknown_axis_names"] == ["mystery_axis"], report
    assert len(report["label_index_conflicts"]) == 1, report
    assert report["total_rows"] == 4, report
    conflict = report["label_index_conflicts"][0]
    assert conflict["axis_name"] == "auth_strength" and conflict["label_index"] == 1, conflict
    assert sorted(conflict["labels"]) == ["STRONG", "WEAK"], conflict
    assert report["model_versions"] == ["v3.0_40974559"], report
    assert report["per_axis_label_counts"]["auth_strength"] == {"STRONG": 1, "WEAK": 1}, report
    assert json.dumps(rows, sort_keys=True, default=str) == snapshot, "input rows mutated"

    text = render_text(report)
    assert isinstance(text, str) and text, "render_text must return a non-empty string"
    assert "mystery_axis" in text, text
    assert "total_rows" in text and "model_versions" in text, text

    # --- 2. edge cases ------------------------------------------------------
    empty = build_report([])
    assert empty["total_rows"] == 0 and empty["axis_names"] == [], empty
    assert empty["unknown_axis_names"] == [] and empty["label_index_conflicts"] == [], empty
    assert empty["label_aliases"] == [] and empty["per_axis_label_counts"] == {}, empty
    assert empty["model_versions"] == [], empty

    alias_rows = [
        {"axis_name": "maintainer_trust", "label": "ESTABLISHED", "label_index": 0},
        {"axis_name": "maintainer_trust", "label": "ESTABLISHED", "label_index": 2},
    ]
    alias_report = build_report(alias_rows)
    assert len(alias_report["label_aliases"]) == 2, alias_report
    assert alias_report["label_aliases"][0] == {
        "label": "ESTABLISHED", "label_index": 0, "axis_name": "maintainer_trust",
    }, alias_report
    assert alias_report["label_index_conflicts"] == [], alias_report

    # --- 3. real app models over an in-memory SQLite session ----------------
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = TS()
    try:
        # only the REQUIRED constructor kwargs -- defaulted columns stay defaulted
        obj = McpLlmAxisScore(id=1, server_id="srv1", axis_name="auth_strength",
                              label="STRONG", model_version="v3.0_40974559")
        obj.label_index = 1
        session.add(obj)
        # distinct server_id: UNIQUE(server_id, axis_name, model_version)
        obj2 = McpLlmAxisScore(id=2, server_id="srv2", axis_name="auth_strength",
                               label="WEAK", model_version="v3.0_40974559")
        obj2.label_index = 1
        session.add(obj2)
        session.commit()

        live = build_report(_load_rows(session))
        assert live["total_rows"] == 2, live
        assert live["unknown_axis_names"] == [], live
        assert len(live["label_index_conflicts"]) == 1, live
        assert live["model_versions"] == ["v3.0_40974559"], live
        assert live["per_axis_label_counts"]["auth_strength"] == {"STRONG": 1, "WEAK": 1}, live
        json.dumps(live)
    finally:
        session.close()

    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Axis label / label_index consistency report")
    ap.add_argument("--self-test", action="store_true", help="run the built-in self-test")
    ap.add_argument("--live", action="store_true", help="report on the real mcp_llm_axis_scores")
    ap.add_argument("--limit", type=int, default=None, help="row limit for the live report")
    args = ap.parse_args(argv)

    if args.live:
        run(limit=args.limit)
        return 0
    return _self_test()


if __name__ == "__main__":
    raise SystemExit(main())
