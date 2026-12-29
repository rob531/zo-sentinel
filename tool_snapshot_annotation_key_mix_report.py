# deps: sqlalchemy
"""tool_snapshot_annotation_key_mix_report.py -- WHICH annotation keys MCP tools
actually declare (destructiveHint, readOnlyHint, idempotentHint, ...).

Pure layer  : summarize(rows) / build_report(rows) -> annotation-key mix report.
Data seam   : load_snapshot_rows(db) reads the REAL app table
               (mcp_tool_list_snapshots) through app.db.get_session and
               app.models.McpToolListSnapshot.

Read-only: no DB writes, no network calls. The pure layer is standard library
only (collections) and never mutates the rows it is given.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from typing import Any, Dict, List, Optional

from app.db import get_session
from app.models import McpToolListSnapshot

# Annotation keys the MCP ecosystem defines. A key outside this set is
# ecosystem-specific and is reported as an unknown annotation key.
STANDARD_ANNOTATION_KEYS = (
    "readOnlyHint",
    "destructiveHint",
    "idempotentHint",
    "openWorldHint",
)

# Value types an annotation value may legitimately take.
KNOWN_VALUE_TYPES = (bool, int, float, str)

MAX_TOP_KEYS = 10


# ---------------------------------------------------------------- pure layer

def _annotation_map(value: Any) -> Dict[str, Any]:
    """Normalise an 'annotations' cell to a dict. None / non-dict -> {}."""
    if isinstance(value, dict):
        return value
    return {}


def _is_known_value(key: str, value: Any) -> bool:
    """True when the key is a standard MCP annotation AND its value has a
    recognised type. Anything else is an unknown annotation value."""
    if key not in STANDARD_ANNOTATION_KEYS:
        return False
    if isinstance(value, bool):
        return True
    return isinstance(value, KNOWN_VALUE_TYPES)


def summarize(rows: List[dict]) -> Dict[str, Any]:
    """Inventory the annotation keys declared by MCP tools.

    rows: dicts with keys 'tool_name' (str), 'annotations' (dict or None) and
    optionally 'param_names' (list or None). A missing / None / non-dict
    'annotations' value is treated as {}.

    Returns {"tools": int,
             "with_annotations": int,
             "annotation_rate": float,
             "key_counts": {annotation_key: int},
             "key_frequency": {annotation_key: {"count": int, "rate": float}},
             "unknown_value_keys": {annotation_key: int},
             "top_keys": [{"key": str, "count": int}, ...]}

    'annotation_rate' is with_annotations / tools. A key's 'rate' is its count
    over the total number of tools. 'top_keys' is ordered by count desc, then
    key asc, capped at 10 entries. The input rows are never mutated.
    """
    rows = list(rows or [])
    tools = len(rows)

    key_counts: Counter = Counter()
    unknown_counts: Counter = Counter()
    with_annotations = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        annotations = _annotation_map(row.get("annotations"))
        if not annotations:
            continue
        with_annotations += 1
        for key, value in annotations.items():
            key = str(key)
            key_counts[key] += 1
            if not _is_known_value(key, value):
                unknown_counts[key] += 1

    annotation_rate = round(with_annotations / tools, 4) if tools else 0.0

    key_frequency = {
        key: {
            "count": int(count),
            "rate": round(count / tools, 4) if tools else 0.0,
        }
        for key, count in key_counts.items()
    }

    top_keys = [
        {"key": key, "count": int(count)}
        for key, count in key_counts.most_common()
    ][:MAX_TOP_KEYS]

    return {
        "tools": tools,
        "with_annotations": with_annotations,
        "annotation_rate": annotation_rate,
        "key_counts": {key: int(count) for key, count in key_counts.items()},
        "key_frequency": key_frequency,
        "unknown_value_keys": {key: int(count) for key, count in unknown_counts.items()},
        "top_keys": top_keys,
    }


def build_report(rows: List[dict]) -> Dict[str, Any]:
    """Same shape as summarize(); the report-builder entry point."""
    return summarize(rows)


# ------------------------------------------------------------- real data layer

def load_snapshot_rows(db, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read mcp_tool_list_snapshots via the app session -> report rows."""
    q = db.query(
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.annotations,
        McpToolListSnapshot.param_names,
    )
    if limit:
        q = q.limit(int(limit))
    out: List[Dict[str, Any]] = []
    for tool_name, annotations, param_names in q.all():
        out.append({
            "tool_name": tool_name or "",
            "annotations": annotations if isinstance(annotations, dict) else None,
            "param_names": param_names if isinstance(param_names, list) else None,
        })
    return out


# ----------------------------------------------------------------------- CLI

def main(argv: Optional[List[str]] = None) -> Dict[str, Any]:
    """Read the real tool-list snapshots and print the mix report as JSON."""
    ap = argparse.ArgumentParser(description="Tool snapshot annotation-key mix report")
    ap.add_argument("--db", action="store_true", help="read the real mcp_tool_list_snapshots rows")
    ap.add_argument("--limit", type=int, default=0, help="cap the number of snapshot rows")
    args = ap.parse_args(argv)

    if not args.db:
        return {}

    gen = get_session()
    db = next(gen)
    try:
        rows = load_snapshot_rows(db, args.limit or None)
    finally:
        try:
            gen.close()
        except Exception:
            pass

    report = build_report(rows)
    print(json.dumps(report, indent=2, sort_keys=False))
    return report


def _self_test() -> int:
    rows = [
        {"tool_name": "read_file", "annotations": {"readOnlyHint": True, "destructiveHint": False},
         "param_names": ["path"]},
        {"tool_name": "write_file", "annotations": {"readOnlyHint": True, "destructiveHint": False},
         "param_names": ["path", "content"]},
        {"tool_name": "delete_file", "annotations": {"readOnlyHint": True, "destructiveHint": False},
         "param_names": ["path"]},
        {"tool_name": "weird_tool", "annotations": {"custom": 42}, "param_names": []},
        {"tool_name": "bare_tool", "annotations": None, "param_names": None},
    ]
    frozen = json.dumps(rows, sort_keys=True)

    rep = summarize(rows)
    assert set(rep) == {"tools", "with_annotations", "annotation_rate", "key_counts",
                        "key_frequency", "unknown_value_keys", "top_keys"}, rep
    assert rep["tools"] == 5, rep
    assert rep["with_annotations"] == 4, rep
    assert rep["annotation_rate"] == 0.8, rep
    assert rep["key_counts"]["readOnlyHint"] == 3, rep
    assert rep["key_counts"]["destructiveHint"] == 3, rep
    assert rep["unknown_value_keys"] == {"custom": 1}, rep
    assert rep["top_keys"][0]["key"] == "readOnlyHint", rep
    assert rep["key_frequency"]["readOnlyHint"]["count"] == 3, rep
    assert rep["key_frequency"]["readOnlyHint"]["rate"] == 0.6, rep
    assert json.dumps(rows, sort_keys=True) == frozen, "input rows were mutated"

    empty = summarize([])
    assert empty["tools"] == 0, empty
    assert empty["with_annotations"] == 0, empty
    assert empty["annotation_rate"] == 0.0, empty
    assert empty["key_counts"] == {}, empty
    assert empty["key_frequency"] == {}, empty
    assert empty["unknown_value_keys"] == {}, empty
    assert empty["top_keys"] == [], empty

    assert build_report(rows) == rep, "build_report must return the summarize shape"

    # real data layer: mcp_tool_list_snapshots over SQLite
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
        s.add(McpToolListSnapshot(id=1, server_id="srv1", read_date="2026-01-01",
                                  tool_name="read_file",
                                  annotations={"readOnlyHint": True}))
        s.add(McpToolListSnapshot(id=2, server_id="srv1", read_date="2026-01-01",
                                  tool_name="delete_file",
                                  annotations={"readOnlyHint": False, "destructiveHint": True}))
        s.add(McpToolListSnapshot(id=3, server_id="srv1", read_date="2026-01-01",
                                  tool_name="bare_tool"))
        s.commit()
        loaded = load_snapshot_rows(s)
        assert len(loaded) == 3, loaded
        db_rep = build_report(loaded)
        assert db_rep["tools"] == 3, db_rep
        assert db_rep["with_annotations"] == 2, db_rep
        assert db_rep["key_counts"]["readOnlyHint"] == 2, db_rep
        assert db_rep["key_counts"]["destructiveHint"] == 1, db_rep
        assert db_rep["unknown_value_keys"] == {}, db_rep
    finally:
        s.close()

    print("PASS")
    return 0


if __name__ == "__main__":
    if "--db" in sys.argv[1:]:
        main([a for a in sys.argv[1:] if a != "--db"])
    else:
        raise SystemExit(_self_test())
