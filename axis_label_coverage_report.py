# deps: sqlalchemy
"""axis_label_coverage_report.py -- audits axis-label coverage across the LLM
scoring table (mcp_llm_axis_scores).

Two layers:
  * pure layer -- axis_label_coverage(rows) takes the axis-score rows from the
    caller and touches nothing else (stdlib only, no network, no writes).
  * data seam -- build_report(conn) reads the REAL app table through the REAL
    app models (app.models.McpLlmAxisScore). The connection is PASSED IN by the
    caller; this module never opens one. app.db.get_session is re-exported so
    callers can wire `Depends(get_session)` without importing app.db themselves.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.db import get_session  # noqa: F401  (re-exported for callers' Depends(...))
from app.models import McpLlmAxisScore

__all__ = ["axis_label_coverage", "build_report", "main", "get_session", "AXES"]

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")


# ---------------------------------------------------------------- pure layer

def axis_label_coverage(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Axis-label coverage over rows of mcp_llm_axis_scores.

    rows: dicts with keys axis_name (str), label (str), label_index (int),
    p_top (float). Rows without a usable axis_name are ignored.

    Returns {"expected_axes": [...7 axes...], "covered_axes": [...],
             "missing_axes": [...], "labels_per_axis": {axis: [label, ...]},
             "duplicate_labels": {axis: [label, ...]}, "row_counts": {axis: int},
             "total_rows": int}.
    duplicate_labels holds the labels of an axis that either recur (same label on
    more than one row) or collide on a label_index (one index, several labels).
    """
    per_axis: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        axis = str(row.get("axis_name") or "").strip()
        if not axis:
            continue
        per_axis[axis].append(row)

    covered = [a for a in AXES if a in per_axis]
    covered.extend(sorted(a for a in per_axis if a not in AXES))
    missing = [a for a in AXES if a not in per_axis]

    labels_per_axis: Dict[str, List[str]] = {}
    duplicate_labels: Dict[str, List[str]] = {}
    row_counts: Dict[str, int] = {}

    for axis in covered:
        entries = per_axis[axis]
        row_counts[axis] = len(entries)
        counts: Counter = Counter()
        seen_labels: set = set()
        index_labels: Dict[int, set] = defaultdict(set)
        for entry in entries:
            label = entry.get("label")
            if label is None:
                continue
            label = str(label).strip()
            if not label:
                continue
            counts[label] += 1
            seen_labels.add(label)
            raw_index = entry.get("label_index")
            if raw_index is None:
                continue
            try:
                index_labels[int(raw_index)].add(label)
            except (TypeError, ValueError):
                continue
        labels_per_axis[axis] = sorted(seen_labels)
        dups = {lbl for lbl, n in counts.items() if n > 1}
        for lbls in index_labels.values():
            if len(lbls) > 1:
                dups |= lbls
        duplicate_labels[axis] = sorted(dups)

    return {
        "expected_axes": list(AXES),
        "covered_axes": covered,
        "missing_axes": missing,
        "labels_per_axis": labels_per_axis,
        "duplicate_labels": duplicate_labels,
        "row_counts": row_counts,
        "total_rows": len(rows or []),
    }


def format_text_report(report: Dict[str, Any]) -> str:
    """Render the coverage report as plain text."""
    lines: List[str] = ["Axis-label coverage", "=" * 38]
    expected = report.get("expected_axes") or []
    covered = report.get("covered_axes") or []
    missing = report.get("missing_axes") or []
    labels_per_axis = report.get("labels_per_axis") or {}
    duplicates = report.get("duplicate_labels") or {}
    row_counts = report.get("row_counts") or {}
    lines.append(f"expected axes : {len(expected)}")
    lines.append(f"covered axes  : {len(covered)}")
    lines.append(f"missing axes  : {', '.join(missing) if missing else '(none)'}")
    lines.append(f"total rows    : {report.get('total_rows', 0)}")
    lines.append("")
    for axis in expected:
        labels = labels_per_axis.get(axis) or []
        dups = duplicates.get(axis) or []
        lines.append(f"{axis:<20} rows={row_counts.get(axis, 0):<7} "
                     f"labels={', '.join(labels) if labels else '(none)'}")
        if dups:
            lines.append(f"{'':<20} duplicate labels: {', '.join(dups)}")
    return "\n".join(lines)


# --------------------------------------------------------------- data seam

def _fetch_rows(conn: Any) -> List[Dict[str, Any]]:
    """Read the REAL axis-score rows through the caller-supplied connection.

    conn: a SQLAlchemy Session or Connection (anything with .execute()).
    """
    stmt = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.label_index,
        McpLlmAxisScore.p_top,
    )
    result = conn.execute(stmt)
    rows: List[Dict[str, Any]] = []
    for row in result.all():
        mapping = getattr(row, "_mapping", None)
        rows.append(dict(mapping) if mapping is not None else dict(row))
    return rows


def build_report(conn: Any) -> Dict[str, Any]:
    """Coverage report over mcp_llm_axis_scores, read via the given connection."""
    report = axis_label_coverage(_fetch_rows(conn))
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["source_table"] = McpLlmAxisScore.__tablename__
    return report


# ------------------------------------------------------------------- CLI

def _self_test() -> int:
    # --- case 1: complete 7 axes ---
    complete = [
        {"axis_name": ax, "label": lbl, "label_index": idx, "p_top": 0.5}
        for ax, lbl, idx in (
            ("overall_risk", "HIGH", 2),
            ("auth_strength", "STRONG", 2),
            ("capability_breadth", "BROAD", 1),
            ("data_sensitivity", "CRITICAL", 3),
            ("network_egress", "EXTERNAL", 1),
            ("maintainer_trust", "ESTABLISHED", 2),
            ("exploit_surface", "MODERATE", 1),
        )
    ]
    rep1 = axis_label_coverage(complete)
    assert rep1["expected_axes"] == list(AXES), rep1
    assert len(rep1["covered_axes"]) == 7, rep1
    assert rep1["missing_axes"] == [], rep1
    assert rep1["total_rows"] == 7, rep1
    assert rep1["row_counts"]["overall_risk"] == 1, rep1
    assert rep1["labels_per_axis"]["overall_risk"] == ["HIGH"], rep1

    # --- case 2: two axes missing ---
    partial = [r for r in complete if r["axis_name"] not in ("network_egress", "exploit_surface")]
    rep2 = axis_label_coverage(partial)
    assert len(rep2["missing_axes"]) == 2, rep2
    assert set(rep2["missing_axes"]) == {"network_egress", "exploit_surface"}, rep2
    assert len(rep2["covered_axes"]) == 5, rep2

    # --- case 3: duplicate labels ---
    dupes = [
        {"axis_name": "overall_risk", "label": "HIGH", "label_index": 2, "p_top": 0.9},
        {"axis_name": "overall_risk", "label": "HIGH", "label_index": 2, "p_top": 0.8},
        {"axis_name": "auth_strength", "label": "WEAK", "label_index": 1, "p_top": 0.3},
        {"axis_name": "auth_strength", "label": "STRONG", "label_index": 1, "p_top": 0.7},
    ]
    rep3 = axis_label_coverage(dupes)
    dup_map = rep3["duplicate_labels"]
    assert any(dup_map.get(axis) for axis in dup_map), rep3
    assert "HIGH" in dup_map.get("overall_risk", []), rep3
    assert set(dup_map.get("auth_strength", [])) == {"WEAK", "STRONG"}, rep3
    assert rep3["row_counts"]["overall_risk"] == 2, rep3

    # --- empty input ---
    empty = axis_label_coverage([])
    assert empty["missing_axes"] == list(AXES), empty
    assert empty["total_rows"] == 0, empty

    # --- DB path: real app models over SQLite (caller supplies the session) ---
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
        for _i, (sid, ax, lbl) in enumerate((("srv1", "overall_risk", "HIGH"),
                                            ("srv1", "auth_strength", "STRONG"),
                                            ("srv2", "overall_risk", "HIGH")), start=1):
            s.add(McpLlmAxisScore(id=_i, server_id=sid, axis_name=ax, label=lbl,
                                  model_version="v3.0_40974559"))
        s.commit()
        rep4 = build_report(s)
        assert rep4["row_counts"]["overall_risk"] == 2, rep4
        assert rep4["row_counts"]["auth_strength"] == 1, rep4
        assert len(rep4["missing_axes"]) == 5, rep4
        assert rep4["source_table"] == "mcp_llm_axis_scores", rep4
        assert "Axis-label coverage" in format_text_report(rep4)
    finally:
        s.close()

    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None, conn: Any = None) -> int:
    ap = argparse.ArgumentParser(description="Axis-label coverage report")
    ap.add_argument("--format", choices=("text", "json"), default="text",
                    help="output format of the report")
    ap.add_argument("--self-test", action="store_true",
                    help="run the built-in self-test")
    args = ap.parse_args(argv)

    if conn is not None:
        report = build_report(conn)
        if args.format == "json":
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(format_text_report(report))
        return 0

    return _self_test()


if __name__ == "__main__":
    raise SystemExit(main())
