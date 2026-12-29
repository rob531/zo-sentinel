"""vuln_link_confidence_gap_report.py -- deterministic confidence-gap report over the
vulnerability link graph (vuln_links).

Offline operator report (NO HTTP route): summarises how much of the advisory->server
linkage rests on weak evidence, with a confidence histogram, a weak-link sample and the
match_basis mix.

Standalone report generator:
    build_report(rows: list[dict]) -> dict
    main() -> int

Data access is READ-ONLY through the app SQLAlchemy session (app.db.get_session +
app.models.VulnLink). The report maths itself is stdlib-only and a pure function of the
rows it is handed. No writes, no network, no DELETE/DROP/TRUNCATE.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

# (label, lower bound inclusive, upper bound exclusive) -- last bucket is closed at 1.0
BUCKETS = (
    ("0.00-0.25", 0.00, 0.25),
    ("0.25-0.50", 0.25, 0.50),
    ("0.50-0.75", 0.50, 0.75),
    ("0.75-1.00", 0.75, 1.00),
)

WEAK_THRESHOLD = 0.5      # a link below this confidence rests on weak evidence
MAX_SAMPLES = 5           # weak links quoted in the report


def bucket_for(value: float) -> str:
    """Map a match_confidence onto its histogram bucket."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    if v < 0.0:
        v = 0.0
    if v > 1.0:
        v = 1.0
    for label, low, high in BUCKETS[:-1]:
        if low <= v < high:
            return label
    return BUCKETS[-1][0]


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _normalise(row: Any) -> Dict[str, Any]:
    """Coerce one input row into the report's row shape."""
    try:
        conf = float(_row_get(row, "match_confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    conf = max(0.0, min(1.0, conf))
    linked_at = _row_get(row, "linked_at")
    if hasattr(linked_at, "isoformat"):
        linked_at = linked_at.isoformat()
    return {
        "server_id": str(_row_get(row, "server_id", "") or ""),
        "advisory_id": str(_row_get(row, "advisory_id", "") or ""),
        "match_confidence": conf,
        "match_basis": str(_row_get(row, "match_basis", "") or "unknown"),
        "linked_at": str(linked_at or ""),
    }


def _generated_at(rows: List[Dict[str, Any]]) -> Optional[str]:
    """Deterministic report stamp: the newest linked_at seen in the rows."""
    stamps = [r["linked_at"] for r in rows if r["linked_at"]]
    if not stamps:
        return None
    return max(stamps)


def build_report(rows: Iterable[Dict[str, Any]]) -> dict:
    """Build the confidence-gap report from link rows.

    Rows are dicts with keys: server_id, advisory_id, match_confidence (0..1),
    match_basis, linked_at (ISO string).
    """
    norm = [_normalise(r) for r in (rows or [])]
    total = len(norm)

    hist_counts: Counter = Counter()
    basis_counts: Counter = Counter()
    servers = set()
    advisories = set()
    weak: List[Dict[str, Any]] = []

    for r in norm:
        hist_counts[bucket_for(r["match_confidence"])] += 1
        basis_counts[r["match_basis"]] += 1
        if r["server_id"]:
            servers.add(r["server_id"])
        if r["advisory_id"]:
            advisories.add(r["advisory_id"])
        if r["match_confidence"] < WEAK_THRESHOLD:
            weak.append(r)

    buckets = [{"bucket": label, "count": int(hist_counts.get(label, 0))}
               for label, _, _ in BUCKETS]

    weak_sorted = sorted(
        weak,
        key=lambda r: (r["match_confidence"], r["server_id"], r["advisory_id"]),
    )
    samples = [
        {
            "server_id": r["server_id"],
            "advisory_id": r["advisory_id"],
            "match_confidence": r["match_confidence"],
        }
        for r in weak_sorted[:MAX_SAMPLES]
    ]

    basis_mix = [
        {"basis": basis, "count": int(count)}
        for basis, count in sorted(basis_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    weak_count = len(weak)
    min_conf = weak_sorted[0]["match_confidence"] if weak_sorted else None

    return {
        "coverage": {
            "links": total,
            "servers_distinct": len(servers),
            "advisories_distinct": len(advisories),
        },
        "confidence_histogram": {"buckets": buckets},
        "weak_links": {
            "count": weak_count,
            "share": round(weak_count / total, 4) if total else 0.0,
            "min_confidence": min_conf,
            "samples": samples,
        },
        "basis_mix": basis_mix,
        "generated_at": _generated_at(norm),
    }


def fetch_rows(db: Session) -> List[Dict[str, Any]]:
    """Read vuln_links (read-only) into the report row shape."""
    rows = db.execute(select(VulnLink)).scalars().all()
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append({
            "server_id": _row_get(r, "server_id") or "",
            "advisory_id": _row_get(r, "advisory_id") or "",
            "match_confidence": float(_row_get(r, "match_confidence") or 0.0),
            "match_basis": _row_get(r, "match_basis") or "unknown",
            "linked_at": _row_get(r, "linked_at"),
        })
    return out


def main() -> int:
    """Run the gap report against the live app DB (read-only) and print it as JSON."""
    try:
        db = next(get_session())
    except Exception as exc:
        print(f"vuln link confidence gap report unavailable: {exc}")
        return 1
    try:
        rows = fetch_rows(db)
    except Exception as exc:
        print(f"vuln link confidence gap report failed: {exc}")
        return 1
    finally:
        try:
            db.close()
        except Exception:
            pass
    report = build_report(rows)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def _self_test() -> None:
    rows = [
        {"server_id": "srv1", "advisory_id": "CVE-2026-0001",
         "match_confidence": 0.95, "match_basis": "repo_exact",
         "linked_at": "2026-01-04T00:00:00+00:00"},
        {"server_id": "srv1", "advisory_id": "CVE-2026-0002",
         "match_confidence": 0.6, "match_basis": "package_exact",
         "linked_at": "2026-01-03T00:00:00+00:00"},
        {"server_id": "srv2", "advisory_id": "CVE-2026-0003",
         "match_confidence": 0.2, "match_basis": "repo_exact",
         "linked_at": "2026-01-02T00:00:00+00:00"},
        {"server_id": "srv3", "advisory_id": "CVE-2026-0004",
         "match_confidence": 0.0, "match_basis": "package_exact",
         "linked_at": "2026-01-01T00:00:00+00:00"},
    ]

    report = build_report(rows)
    assert report, "report must not be empty"

    buckets = report["confidence_histogram"]["buckets"]
    assert sum(b["count"] for b in buckets) == 4, report
    assert len(buckets) == 4, report

    assert report["weak_links"]["count"] == 2, report
    assert report["weak_links"]["min_confidence"] == 0.0, report
    assert len(report["weak_links"]["samples"]) == 2, report
    assert report["weak_links"]["samples"][0]["match_confidence"] == 0.0, report

    assert report["coverage"] == {
        "links": 4, "servers_distinct": 3, "advisories_distinct": 4}, report

    bases = {r["match_basis"] for r in rows}
    assert len(report["basis_mix"]) == len(bases), report
    assert {b["basis"] for b in report["basis_mix"]} == bases, report
    assert sum(b["count"] for b in report["basis_mix"]) == 4, report

    assert report["generated_at"] == "2026-01-04T00:00:00+00:00", report

    empty = build_report([])
    assert empty["coverage"]["links"] == 0, empty
    assert sum(b["count"] for b in empty["confidence_histogram"]["buckets"]) == 0, empty
    assert empty["weak_links"]["count"] == 0, empty
    assert empty["basis_mix"] == [], empty
    print("PASS")


if __name__ == "__main__":
    _self_test()
