"""axis_label_index_consistency_report.py -- consistency audit for the 7 risk axes.

Audits the stored label_index / label ordering of the SFT axis rows in
`mcp_llm_axis_scores` and flags three classes of inconsistency:
  * duplicate_label_index -- the same label_index twice for one (server, axis)
  * index_gap            -- a hole in the label_index sequence for one (server, axis)
  * label_axis_mismatch  -- a label that is not valid for that axis

Rows are grouped per (server_id, axis_name[, model_version]) so the audit is
per-server, not global: every server legitimately stores index 0 for an axis.

Read-only: no writes, no network, no CSV/JSON inputs. `build_report(rows)` is a
pure function over the passed rows; the DB path reads the REAL app data layer
(app.db / app.models) through `get_session`.
"""
# deps: sqlalchemy
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

# The 7 known risk axes. No axis beyond these is invented here.
KNOWN_AXES: Tuple[str, ...] = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

# Canonical per-axis label ladders (schemas/risk_axis_mapping_v1.json).
AXIS_LABEL_LADDERS: Dict[str, Tuple[str, ...]] = {
    "overall_risk": ("LOW", "MEDIUM", "HIGH", "CRITICAL"),
    "auth_strength": ("STRONG", "MODERATE", "WEAK", "UNKNOWN"),
    "capability_breadth": ("NARROW", "MODERATE", "BROAD", "UNKNOWN"),
    "data_sensitivity": ("PUBLIC", "INTERNAL", "SENSITIVE", "CRITICAL", "UNKNOWN"),
    "network_egress": ("NONE", "INTERNAL", "EXTERNAL", "ARBITRARY", "UNKNOWN"),
    "maintainer_trust": ("ESTABLISHED", "VERIFIED", "COMMUNITY", "UNKNOWN_AUTHOR",
                         "SUSPICIOUS"),
    "exploit_surface": ("MINIMAL", "LIMITED", "MODERATE", "BROAD", "UNKNOWN"),
}


# ---------------------------------------------------------------- helpers


def _normalise(label: Any) -> str:
    if label is None:
        return ""
    return str(label).strip().upper().replace("-", "_").replace(" ", "_")


def _as_index(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _label_valid_for_axis(axis_name: str, label: Any) -> bool:
    ladder = AXIS_LABEL_LADDERS.get(axis_name)
    if ladder is None:
        return True  # unknown axis: reported separately, not as a label mismatch
    normalised = _normalise(label)
    if not normalised:
        return True  # no label stored -> nothing to contradict
    return normalised in ladder


# ---------------------------------------------------------------- report


def build_report(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Audit label_index / label ordering for the given axis rows.

    Args:
        rows: dicts with keys server_id (str), axis_name (str), label (str),
            label_index (int). `model_version` is optional and, when present,
            is part of the grouping key (the table's uniqueness is
            server_id + axis_name + model_version).

    Returns:
        {"axes": int, "rows": int,
         "issues": [{"server_id", "axis_name", "issue", "detail"}],
         "issue_count": int}
    """
    row_list = list(rows or [])
    issues: List[Dict[str, str]] = []

    groups: Dict[Tuple[str, str, str], List[Tuple[Any, Optional[int]]]] = {}
    axis_names: set = set()
    total_rows = 0

    for row in row_list:
        if not isinstance(row, dict):
            continue
        total_rows += 1
        server_id = str(row.get("server_id") or "")
        axis_name = str(row.get("axis_name") or "")
        label = row.get("label")
        label_index = _as_index(row.get("label_index"))
        model_version = row.get("model_version")
        mv_key = str(model_version) if model_version is not None else ""
        axis_names.add(axis_name)
        groups.setdefault((server_id, axis_name, mv_key), []).append((label, label_index))

    for (server_id, axis_name, _mv), entries in groups.items():
        if axis_name not in KNOWN_AXES:
            issues.append({
                "server_id": server_id,
                "axis_name": axis_name,
                "issue": "unknown_axis",
                "detail": "axis_name is not one of the 7 known risk axes",
            })
            continue

        counts: Dict[int, int] = {}
        for _label, label_index in entries:
            if label_index is None:
                continue
            counts[label_index] = counts.get(label_index, 0) + 1
        for label_index in sorted(counts):
            if counts[label_index] > 1:
                issues.append({
                    "server_id": server_id,
                    "axis_name": axis_name,
                    "issue": "duplicate_label_index",
                    "detail": "label_index {} appears {} times".format(
                        label_index, counts[label_index]),
                })

        ordered = sorted(counts)
        for prev, nxt in zip(ordered, ordered[1:]):
            missing = list(range(prev + 1, nxt))
            if missing:
                issues.append({
                    "server_id": server_id,
                    "axis_name": axis_name,
                    "issue": "index_gap",
                    "detail": "missing label_index values between {} and {}: {}".format(
                        prev, nxt, ",".join(str(m) for m in missing)),
                })

        for label, _label_index in entries:
            if not _label_valid_for_axis(axis_name, label):
                issues.append({
                    "server_id": server_id,
                    "axis_name": axis_name,
                    "issue": "label_axis_mismatch",
                    "detail": "label {!r} is not a valid label for axis {!r}".format(
                        str(label), axis_name),
                })

    issues.sort(key=lambda i: (i["server_id"], i["axis_name"], i["issue"], i["detail"]))

    return {
        "axes": len(axis_names),
        "rows": total_rows,
        "issues": issues,
        "issue_count": len(issues),
    }


# ---------------------------------------------------------------- data access


def fetch_rows(db: Session) -> List[Dict[str, Any]]:
    """Read the axis rows from the REAL app data layer (mcp_llm_axis_scores)."""
    result = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            McpLlmAxisScore.model_version,
        )
    ).all()
    return [
        {
            "server_id": str(server_id),
            "axis_name": str(axis_name),
            "label": label,
            "label_index": label_index,
            "model_version": model_version,
        }
        for server_id, axis_name, label, label_index, model_version in result
    ]


@contextmanager
def _session_scope(db: Optional[Session]) -> Iterator[Session]:
    """Use the caller's session when given, else open one via the app dependency."""
    if db is not None:
        yield db
        return
    gen = get_session()
    session: Session = next(gen)
    try:
        yield session
    finally:
        session.close()
        try:
            next(gen)
        except StopIteration:
            pass


# ---------------------------------------------------------------- entrypoint


def main(rows: Optional[List[Dict[str, Any]]] = None,
         db: Optional[Session] = None) -> int:
    """Write the JSON report to stdout; returns the process exit code."""
    if rows is None:
        with _session_scope(db) as session:
            rows = fetch_rows(session)
    report = build_report(rows)
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    print("axis_label_index_consistency: axes={axes} rows={rows} issues={issue_count}".format(
        **report))
    return 0


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite session
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    LADDER_ROWS = (
        ("overall_risk", "LOW", 0),
        ("auth_strength", "STRONG", 0),
        ("capability_breadth", "NARROW", 0),
        ("data_sensitivity", "PUBLIC", 0),
        ("network_egress", "NONE", 0),
        ("maintainer_trust", "ESTABLISHED", 0),
        ("exploit_surface", "MINIMAL", 0),
    )

    def _rows(server_id, axes):
        return [{"server_id": server_id, "axis_name": ax, "label": lbl,
                 "label_index": idx} for ax, lbl, idx in axes]

    # server A: a duplicated label_index on one axis
    a_rows = _rows("srv_a", LADDER_ROWS)
    a_rows.append({"server_id": "srv_a", "axis_name": "overall_risk",
                   "label": "LOW", "label_index": 0})

    # server B: a gap in the label_index sequence of one axis
    b_rows = _rows("srv_b", LADDER_ROWS)
    b_rows.append({"server_id": "srv_b", "axis_name": "auth_strength",
                   "label": "WEAK", "label_index": 2})

    # server C: clean
    c_rows = _rows("srv_c", LADDER_ROWS)

    report = build_report(a_rows + b_rows + c_rows)
    assert report["rows"] == 23, report
    assert report["axes"] == 7, report

    dupes = [i for i in report["issues"] if i["issue"] == "duplicate_label_index"]
    assert len(dupes) == 1, report
    assert dupes[0]["server_id"] == "srv_a", report
    assert dupes[0]["axis_name"] == "overall_risk", report

    gaps = [i for i in report["issues"] if i["issue"] == "index_gap"]
    assert len(gaps) == 1, report
    assert gaps[0]["server_id"] == "srv_b", report
    assert gaps[0]["axis_name"] == "auth_strength", report
    assert "1" in gaps[0]["detail"], report

    clean = build_report(c_rows)
    assert clean["issue_count"] == 0, clean
    assert clean["issues"] == [], clean
    assert clean["rows"] == 7 and clean["axes"] == 7, clean

    # edge: a label that is not valid for its axis
    bad = _rows("srv_d", LADDER_ROWS)
    bad.append({"server_id": "srv_d", "axis_name": "auth_strength",
                "label": "CRITICAL", "label_index": 1})
    mismatches = [i for i in build_report(bad)["issues"]
                  if i["issue"] == "label_axis_mismatch"]
    assert len(mismatches) == 1 and mismatches[0]["server_id"] == "srv_d", bad

    # edge: an axis outside the 7 known names is flagged, not invented
    unknown = build_report([{"server_id": "srv_e", "axis_name": "axis1",
                             "label": "x", "label_index": 0}])
    assert unknown["issue_count"] == 1, unknown
    assert unknown["issues"][0]["issue"] == "unknown_axis", unknown

    # edge: empty input
    empty = build_report([])
    assert empty == {"axes": 0, "rows": 0, "issues": [], "issue_count": 0}, empty

    # the REAL data layer path: seed SQLite, read back through the app models
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    for i, (ax, lbl) in enumerate((
            ("overall_risk", "HIGH"), ("auth_strength", "STRONG"),
            ("capability_breadth", "BROAD"), ("data_sensitivity", "CRITICAL"),
            ("network_egress", "EXTERNAL"), ("maintainer_trust", "ESTABLISHED"),
            ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=i, server_id="srv_db", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.commit()

    db_rows = fetch_rows(s)
    assert len(db_rows) == 7, db_rows
    assert db_rows[0]["server_id"] == "srv_db", db_rows
    db_report = build_report(db_rows)
    assert db_report["rows"] == 7 and db_report["axes"] == 7, db_report
    assert db_report["issue_count"] == 0, db_report

    # main() prints JSON and returns 0
    assert main(rows=c_rows) == 0
    s.close()
    print("PASS")
