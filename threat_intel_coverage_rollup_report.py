# deps: sqlalchemy
"""threat_intel_coverage_rollup_report.py -- coverage rollup for threat-intel refs.

Rolls up threat_intel_refs (app Postgres) by source and indicator_type so the
freshness / ingestion surface can be audited. The aggregation is a PURE function
over plain dicts (the caller supplies the rows); the live read path pulls the
same rows from the app Postgres via app.db / app.models.ThreatIntelRef.

Interface:
    build_rollup(rows: list[dict]) -> dict
    render_report(rollup: dict) -> str

Run:  python3 threat_intel_coverage_rollup_report.py
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from app.db import get_session
from app.models import ThreatIntelRef

_ROW_FIELDS = ("source", "indicator_type", "is_aggregator", "pulse_id", "fetched_at")


def _iso(value: Any) -> Any:
    """Datetimes -> ISO 8601 strings; everything else passes through unchanged."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y")
    return bool(value)


def build_rollup(rows: List[dict]) -> dict:
    """Pure: rows -> coverage rollup.

    Each row: {"source": str, "indicator_type": str, "is_aggregator": bool,
               "pulse_id": str | None, "fetched_at": str | None}.

    Returns:
        {"total": int,
         "by_source": [{"source": str, "count": int, "aggregator_count": int,
                        "indicator_types": int, "last_fetched": str | None}],
         "by_type": [{"indicator_type": str, "count": int, "distinct_pulses": int}],
         "stale_fraction": float}
    """
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    total = len(rows)

    sources: Dict[str, Dict[str, Any]] = {}
    types: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        source = str(row.get("source") or "")
        itype = str(row.get("indicator_type") or "")
        fetched = _iso(row.get("fetched_at"))
        if fetched is not None and not isinstance(fetched, str):
            fetched = str(fetched)

        entry = sources.setdefault(source, {"count": 0, "aggregator_count": 0,
                                            "types": set(), "last_fetched": None})
        entry["count"] += 1
        if _truthy(row.get("is_aggregator")):
            entry["aggregator_count"] += 1
        entry["types"].add(itype)
        if fetched:
            if entry["last_fetched"] is None or fetched > entry["last_fetched"]:
                entry["last_fetched"] = fetched

        tentry = types.setdefault(itype, {"count": 0, "pulses": set()})
        tentry["count"] += 1
        pulse_id = row.get("pulse_id")
        if pulse_id:
            tentry["pulses"].add(str(pulse_id))

    by_source = [
        {"source": source,
         "count": e["count"],
         "aggregator_count": e["aggregator_count"],
         "indicator_types": len(e["types"]),
         "last_fetched": e["last_fetched"]}
        for source, e in sorted(sources.items())
    ]
    by_type = [
        {"indicator_type": itype,
         "count": e["count"],
         "distinct_pulses": len(e["pulses"])}
        for itype, e in sorted(types.items())
    ]

    stale = sum(1 for row in rows if not row.get("fetched_at"))
    stale_fraction = (stale / total) if total else 0.0

    return {
        "total": total,
        "by_source": by_source,
        "by_type": by_type,
        "stale_fraction": stale_fraction,
    }


def render_report(rollup: dict) -> str:
    """Fixed-width plain-text rendering of a rollup dict."""
    rollup = rollup or {}
    lines: List[str] = ["THREAT INTEL COVERAGE ROLLUP", ""]

    src_header = (f"{'SOURCE':<20}{'COUNT':>8}{'AGG':>6}{'TYPES':>7}  {'LAST_FETCHED'}")
    lines.append(src_header)
    lines.append("-" * len(src_header))
    for entry in rollup.get("by_source", []):
        last = entry.get("last_fetched") or "-"
        lines.append(f"{str(entry.get('source', '')):<20}"
                     f"{int(entry.get('count', 0)):>8}"
                     f"{int(entry.get('aggregator_count', 0)):>6}"
                     f"{int(entry.get('indicator_types', 0)):>7}  {last}")
    lines.append("")

    type_header = (f"{'INDICATOR_TYPE':<20}{'COUNT':>8}{'PULSES':>8}")
    lines.append(type_header)
    lines.append("-" * len(type_header))
    for entry in rollup.get("by_type", []):
        lines.append(f"{str(entry.get('indicator_type', '')):<20}"
                     f"{int(entry.get('count', 0)):>8}"
                     f"{int(entry.get('distinct_pulses', 0)):>8}")
    lines.append("")

    lines.append(f"TOTAL INDICATORS: {int(rollup.get('total', 0))}")
    lines.append(f"STALE FRACTION: {float(rollup.get('stale_fraction', 0.0)):.2%}")
    return "\n".join(lines)


def _rows_from(session: Any) -> List[dict]:
    records = session.query(ThreatIntelRef).all()
    return [{f: getattr(r, f, None) for f in _ROW_FIELDS} for r in records]


def load_rows(session: Optional[Any] = None) -> List[dict]:
    """Live read: threat_intel_refs -> plain dicts in the rollup input shape."""
    if session is not None:
        return _rows_from(session)
    gen = get_session()
    session = next(gen)
    try:
        return _rows_from(session)
    finally:
        gen.close()


def report_from_db() -> dict:
    """Live rollup over the app Postgres threat_intel_refs table."""
    return build_rollup(load_rows())


def _self_test() -> None:
    rows = [
        {"source": "otx", "indicator_type": "cve", "is_aggregator": False,
         "pulse_id": "p1", "fetched_at": "2026-01-02T03:04:05"},
        {"source": "otx", "indicator_type": "domain", "is_aggregator": True,
         "pulse_id": "p2", "fetched_at": "2026-01-03T03:04:05"},
        {"source": "abusech", "indicator_type": "cve", "is_aggregator": False,
         "pulse_id": "p3", "fetched_at": None},
        {"source": "abusech", "indicator_type": "hash", "is_aggregator": False,
         "pulse_id": None, "fetched_at": "2026-01-04T03:04:05"},
    ]
    roll = build_rollup(rows)
    assert roll["total"] == 4, roll
    assert len(roll["by_source"]) == 2, roll
    otx = next(s for s in roll["by_source"] if s["source"] == "otx")
    assert otx["aggregator_count"] == 1, roll
    assert otx["indicator_types"] == 2, roll
    assert otx["last_fetched"] == "2026-01-03T03:04:05", roll
    abuse = next(s for s in roll["by_source"] if s["source"] == "abusech")
    assert abuse["aggregator_count"] == 0, roll
    assert abuse["last_fetched"] == "2026-01-04T03:04:05", roll
    stale = roll["stale_fraction"]
    assert isinstance(stale, float) and 0.0 <= stale <= 1.0, roll
    assert abs(stale - 0.25) < 1e-9, roll
    assert len(roll["by_type"]) == 3, roll
    cve = next(t for t in roll["by_type"] if t["indicator_type"] == "cve")
    assert cve["count"] == 2 and cve["distinct_pulses"] == 2, roll

    report = render_report(roll)
    assert "THREAT INTEL COVERAGE ROLLUP" in report, report
    assert "otx" in report and "abusech" in report, report

    empty = build_rollup([])
    assert empty["total"] == 0, empty
    assert empty["by_source"] == [] and empty["by_type"] == [], empty
    assert empty["stale_fraction"] == 0.0, empty
    assert "THREAT INTEL COVERAGE ROLLUP" in render_report(empty)


def main() -> int:
    try:
        _self_test()
    except AssertionError as exc:
        print(f"FAIL: {exc}")
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(f"FAIL: {exc}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
