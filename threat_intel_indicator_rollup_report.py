# deps: sqlalchemy
"""threat_intel_indicator_rollup_report.py -- read-only rollup of the external
threat-intelligence indicator corpus (app Postgres table `threat_intel_refs`,
model app.models.ThreatIntelRef).

Answers one question for the surface: how much external intel actually backs
our findings -- by indicator_type, by source, by aggregator flag, and how much
of it is stale. It never touches mcp_threat_associations and never writes.

Public interface:
    build_threat_intel_indicator_rollup_report(session=None, now=None,
                                                stale_days=30) -> dict
      -> {"generated_at": iso8601,
          "total_refs": int,
          "by_indicator_type": [{"indicator_type": str, "ref_count": int,
                                  "distinct_values": int}],
          "by_source": [{"source": str, "ref_count": int,
                         "aggregator_count": int}],
          "aggregator_ratio": float,
          "stale_over_threshold": int,
          "oldest_fetched_at": iso | None}

Rules:
  * every indicator_type value is counted (no allowlist of known types).
  * a row with a NULL indicator_value counts toward ref_count but not toward
    distinct_values.
  * a row whose fetched_at is missing/unparseable has UNKNOWN age: counted as
    stale (it cannot be shown to be fresh).

Run:  python3 threat_intel_indicator_rollup_report.py
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.db import get_session
from app.models import ThreatIntelRef

DEFAULT_STALE_DAYS = 30

_ROW_FIELDS = ("id", "indicator_type", "indicator_value", "source",
               "is_aggregator", "fetched_at")


def _parse_ts(value: Any) -> Optional[datetime]:
    """Tolerant timestamp parse: datetime, ISO 8601 (trailing 'Z' allowed),
    'YYYY-MM-DD HH:MM:SS'. Never raises; None means 'unknown'."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt: Optional[datetime] = None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _iso(value: Any) -> Optional[str]:
    dt = _parse_ts(value)
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y")
    return bool(value)


def _text(value: Any) -> str:
    return str(value) if value is not None else ""


def build_rollup(rows: List[dict], now: Optional[datetime] = None,
                 stale_days: int = DEFAULT_STALE_DAYS) -> dict:
    """Pure: indicator-ref dicts -> rollup payload."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    threshold = int(stale_days)

    total_refs = 0
    aggregator_refs = 0
    stale_refs = 0
    oldest: Optional[datetime] = None

    types: Dict[str, Dict[str, Any]] = {}
    sources: Dict[str, Dict[str, int]] = {}

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        total_refs += 1

        itype = _text(row.get("indicator_type"))
        source = _text(row.get("source"))

        tentry = types.setdefault(itype, {"ref_count": 0, "_values": set()})
        tentry["ref_count"] += 1
        value = row.get("indicator_value")
        if value is not None and str(value) != "":
            tentry["_values"].add(str(value))

        sentry = sources.setdefault(source, {"ref_count": 0, "aggregator_count": 0})
        sentry["ref_count"] += 1
        if _truthy(row.get("is_aggregator")):
            sentry["aggregator_count"] += 1
            aggregator_refs += 1

        ts = _parse_ts(row.get("fetched_at"))
        if ts is None:
            stale_refs += 1
        else:
            if (now - ts) >= timedelta(days=threshold):
                stale_refs += 1
            if oldest is None or ts < oldest:
                oldest = ts

    by_indicator_type = [
        {"indicator_type": itype,
         "ref_count": e["ref_count"],
         "distinct_values": len(e["_values"])}
        for itype, e in sorted(types.items())
    ]
    by_source = [
        {"source": source,
         "ref_count": e["ref_count"],
         "aggregator_count": e["aggregator_count"]}
        for source, e in sorted(sources.items())
    ]

    return {
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "total_refs": total_refs,
        "by_indicator_type": by_indicator_type,
        "by_source": by_source,
        "aggregator_ratio": (aggregator_refs / total_refs) if total_refs else 0.0,
        "stale_over_threshold": stale_refs,
        "oldest_fetched_at": oldest.astimezone(timezone.utc).isoformat() if oldest else None,
    }


def _rows_from_session(session: Any) -> List[dict]:
    stmt = select(
        ThreatIntelRef.id,
        ThreatIntelRef.indicator_type,
        ThreatIntelRef.indicator_value,
        ThreatIntelRef.source,
        ThreatIntelRef.is_aggregator,
        ThreatIntelRef.fetched_at,
    )
    return [
        {"id": r.id,
         "indicator_type": r.indicator_type,
         "indicator_value": r.indicator_value,
         "source": r.source,
         "is_aggregator": r.is_aggregator,
         "fetched_at": r.fetched_at}
        for r in session.execute(stmt).all()
    ]


def build_threat_intel_indicator_rollup_report(session: Any = None,
                                                now: Optional[datetime] = None,
                                                stale_days: int = DEFAULT_STALE_DAYS) -> dict:
    """Live rollup over the app Postgres threat_intel_refs table.

    SELECT-only. When no session is supplied, one is taken from the app.db
    session dependency and closed again.
    """
    now = now or datetime.now(timezone.utc)
    if session is not None:
        rows = _rows_from_session(session)
    else:
        gen = get_session()
        session = next(gen)
        try:
            rows = _rows_from_session(session)
        finally:
            gen.close()
    return build_rollup(rows, now=now, stale_days=stale_days)


def render_report(payload: dict) -> str:
    """Fixed-width plain-text rendering of the rollup payload."""
    payload = payload or {}
    lines: List[str] = ["THREAT INTEL INDICATOR ROLLUP", ""]

    header = f"{'INDICATOR_TYPE':<24}{'REFS':>8}{'DISTINCT':>10}"
    lines.append(header)
    lines.append("-" * len(header))
    for entry in payload.get("by_indicator_type") or []:
        lines.append(f"{_text(entry.get('indicator_type'))[:24]:<24}"
                     f"{int(entry.get('ref_count', 0)):>8}"
                     f"{int(entry.get('distinct_values', 0)):>10}")
    lines.append("")

    header = f"{'SOURCE':<24}{'REFS':>8}{'AGGREGATORS':>12}"
    lines.append(header)
    lines.append("-" * len(header))
    for entry in payload.get("by_source") or []:
        lines.append(f"{_text(entry.get('source'))[:24]:<24}"
                     f"{int(entry.get('ref_count', 0)):>8}"
                     f"{int(entry.get('aggregator_count', 0)):>12}")
    lines.append("")

    lines.append(f"TOTAL REFS: {int(payload.get('total_refs', 0))}")
    lines.append(f"AGGREGATOR RATIO: {float(payload.get('aggregator_ratio', 0.0)):.2%}")
    lines.append(f"STALE OVER THRESHOLD: {int(payload.get('stale_over_threshold', 0))}")
    lines.append(f"OLDEST FETCHED AT: {payload.get('oldest_fetched_at') or '-'}")
    lines.append(f"GENERATED AT: {payload.get('generated_at') or '-'}")
    return "\n".join(lines)


def _seed(session: Any, now: datetime) -> None:
    """8 refs: 2 indicator_types, 2 sources, mixed aggregator flags, one
    duplicate indicator_value, one stale fetched_at."""
    def ts(days: int) -> datetime:
        return now - timedelta(days=days)

    rows = [
        (1, "cve", "CVE-2026-0001", "otx", False, ts(1)),
        (2, "cve", "CVE-2026-0002", "otx", False, ts(2)),
        (3, "cve", "CVE-2026-0001", "otx", True, ts(3)),
        (4, "cve", "CVE-2026-0003", "abusech", True, ts(5)),
        (5, "domain", "evil.example", "otx", False, ts(6)),
        (6, "domain", "bad.example", "otx", False, ts(40)),
        (7, "domain", "bad.example", "abusech", True, ts(7)),
        (8, "domain", "zzz.example", "abusech", False, ts(8)),
    ]
    for (rid, itype, ivalue, source, agg, fetched) in rows:
        session.add(ThreatIntelRef(
            id=rid, indicator_type=itype, indicator_value=ivalue,
            pulse_id=f"pulse-{rid}", pulse_name=f"Pulse {rid}",
            is_aggregator=agg, source=source,
            source_url=f"https://otx.example/pulse/{rid}",
            fetched_at=fetched,
        ))
    session.commit()


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    ThreatIntelRef.__table__.create(eng)
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = Session()
    try:
        _seed(session, now)

        payload = build_threat_intel_indicator_rollup_report(session=session,
                                                             now=now, stale_days=30)
        assert payload["total_refs"] == 8, payload
        assert len(payload["by_indicator_type"]) == 2, payload
        assert len(payload["by_source"]) == 2, payload
        assert sum(e["ref_count"] for e in payload["by_source"]) == 8, payload
        assert 0.0 <= payload["aggregator_ratio"] <= 1.0, payload
        assert payload["stale_over_threshold"] == 1, payload
        assert payload["oldest_fetched_at"] == (now - timedelta(days=40)).isoformat(), payload
        assert payload["generated_at"] == now.isoformat(), payload

        types = {e["indicator_type"]: e for e in payload["by_indicator_type"]}
        assert types["cve"]["ref_count"] == 4, payload
        assert types["cve"]["distinct_values"] == 3, payload   # CVE-2026-0001 twice
        assert types["domain"]["ref_count"] == 4, payload
        assert types["domain"]["distinct_values"] == 3, payload  # bad.example twice

        sources = {e["source"]: e for e in payload["by_source"]}
        assert sources["otx"]["ref_count"] == 5, payload
        assert sources["otx"]["aggregator_count"] == 1, payload
        assert sources["abusech"]["ref_count"] == 3, payload
        assert sources["abusech"]["aggregator_count"] == 2, payload

        text = render_report(payload)
        assert "THREAT INTEL INDICATOR ROLLUP" in text, text
        assert "cve" in text and "domain" in text, text

        # edge: an unknown indicator_type is still counted
        unknown = build_rollup(
            [{"indicator_type": "hash", "indicator_value": "abc123",
              "source": "otx", "is_aggregator": False,
              "fetched_at": (now - timedelta(days=1)).isoformat()}],
            now=now)
        assert unknown["total_refs"] == 1, unknown
        assert unknown["by_indicator_type"][0]["indicator_type"] == "hash", unknown

        # edge: NULL indicator_value counts toward ref_count, not distinct_values
        null_value = build_rollup(
            [{"indicator_type": "cve", "indicator_value": None, "source": "otx",
              "is_aggregator": False, "fetched_at": (now - timedelta(days=1)).isoformat()}],
            now=now)
        assert null_value["by_indicator_type"][0]["ref_count"] == 1, null_value
        assert null_value["by_indicator_type"][0]["distinct_values"] == 0, null_value

        # edge: empty corpus
        empty = build_rollup([], now=now)
        assert empty["total_refs"] == 0, empty
        assert empty["by_indicator_type"] == [] and empty["by_source"] == [], empty
        assert empty["aggregator_ratio"] == 0.0, empty
        assert empty["stale_over_threshold"] == 0, empty
        assert empty["oldest_fetched_at"] is None, empty
        assert render_report(empty)
    finally:
        session.close()


def run() -> int:
    """Self-test entry point: 0 on success."""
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
    raise SystemExit(run())
