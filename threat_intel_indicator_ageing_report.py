#!/usr/bin/env python3
"""threat_intel_indicator_ageing_report.py -- indicator-age (decay) report over
the external threat-intel reference corpus (app Postgres table
`threat_intel_refs`, model app.models.ThreatIntelRef).

The ageing math is a PURE function over plain dicts
(age_threat_intel_indicators / render_report) so it is testable without a
database; the live read path pulls the same rows from the app Postgres via
app.db.get_session + app.models.ThreatIntelRef.

Output (age_threat_intel_indicators):
    {generated_at, stale_after_days, total, stale, fresh,
     by_type:   [{indicator_type, total, stale, oldest_fetched_at}],
     by_source: [{source, total, stale}],
     stale_indicators: [{id, indicator_type, source, fetched_at, age_days}]}

A row whose fetched_at is missing or unparseable has an UNKNOWN age: it is
counted as stale and reported with age_days = -1.

Run:  python3 threat_intel_indicator_ageing_report.py
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db import get_session
from app.models import ThreatIntelRef

DEFAULT_STALE_AFTER_DAYS = 30

_ROW_FIELDS = ("id", "indicator_type", "indicator_value", "pulse_id", "pulse_name",
               "pulse_created", "is_aggregator", "source", "source_url", "fetched_at")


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


def _text(value: Any) -> str:
    return str(value) if value is not None else ""


def _sort_key_id(row_id: Any) -> tuple:
    if isinstance(row_id, int):
        return (0, row_id, "")
    if isinstance(row_id, str) and row_id.isdigit():
        return (0, int(row_id), "")
    return (1, 0, _text(row_id))


def age_threat_intel_indicators(ref_rows: List[dict], now_iso: str,
                                 stale_after_days: int = DEFAULT_STALE_AFTER_DAYS) -> dict:
    """Pure: ref dicts -> indicator-age report. now_iso is the reference 'now'.
    An indicator is stale when its age in whole days reaches stale_after_days.
    A missing or unparseable fetched_at is an UNKNOWN age: counted as stale with
    age_days = -1."""
    now = _parse_ts(now_iso) or datetime.now(timezone.utc)
    threshold = int(stale_after_days)

    total = 0
    stale_count = 0
    by_type: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    by_source: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    stale_indicators: List[dict] = []

    for row in ref_rows or []:
        if not isinstance(row, dict):
            continue
        total += 1

        indicator_type = _text(row.get("indicator_type")) or "unknown"
        source = _text(row.get("source")) or "unknown"

        type_entry = by_type.get(indicator_type)
        if type_entry is None:
            type_entry = {"indicator_type": indicator_type, "total": 0, "stale": 0,
                          "oldest_fetched_at": None}
            by_type[indicator_type] = type_entry
        type_entry["total"] += 1

        source_entry = by_source.get(source)
        if source_entry is None:
            source_entry = {"source": source, "total": 0, "stale": 0}
            by_source[source] = source_entry
        source_entry["total"] += 1

        ts = _parse_ts(row.get("fetched_at"))
        if ts is None:
            age_days = -1
            is_stale = True
        else:
            age_days = (now - ts).days
            if age_days < 0:
                age_days = 0
            is_stale = age_days >= threshold
            iso = ts.astimezone(timezone.utc).isoformat()
            oldest = type_entry["oldest_fetched_at"]
            if oldest is None or iso < oldest:
                type_entry["oldest_fetched_at"] = iso

        if is_stale:
            stale_count += 1
            type_entry["stale"] += 1
            source_entry["stale"] += 1
            stale_indicators.append({
                "id": row.get("id"),
                "indicator_type": indicator_type,
                "source": source,
                "fetched_at": _iso(row.get("fetched_at")),
                "age_days": age_days,
            })

    stale_indicators.sort(key=lambda r: (_sort_key_id(r.get("id")),
                                          r.get("indicator_type") or "",
                                          r.get("source") or "",
                                          r.get("fetched_at") or ""))

    return {
        "generated_at": now_iso,
        "stale_after_days": threshold,
        "total": total,
        "stale": stale_count,
        "fresh": total - stale_count,
        "by_type": [by_type[k] for k in sorted(by_type)],
        "by_source": [by_source[k] for k in sorted(by_source)],
        "stale_indicators": stale_indicators,
    }


def render_report(payload: dict) -> str:
    """Pure: report payload -> fixed-width plain-text table, one section per bucket."""
    payload = payload or {}
    lines: List[str] = []
    lines.append("THREAT INTEL INDICATOR AGEING REPORT")
    lines.append("=" * 72)
    lines.append(f"generated at      : {payload.get('generated_at') or '-'}")
    lines.append(f"stale after       : {payload.get('stale_after_days', DEFAULT_STALE_AFTER_DAYS)} days")
    lines.append(f"total indicators  : {payload.get('total', 0)}")
    lines.append(f"stale             : {payload.get('stale', 0)}")
    lines.append(f"fresh             : {payload.get('fresh', 0)}")
    lines.append("")

    lines.append("by indicator type")
    lines.append(f"{'indicator_type':<24}{'total':>8}{'stale':>8}  oldest_fetched_at")
    lines.append("-" * 72)
    for entry in payload.get("by_type") or []:
        lines.append(f"{_text(entry.get('indicator_type'))[:24]:<24}"
                     f"{entry.get('total', 0):>8}{entry.get('stale', 0):>8}  "
                     f"{entry.get('oldest_fetched_at') or '-'}")
    lines.append("")

    lines.append("by source")
    lines.append(f"{'source':<32}{'total':>8}{'stale':>8}")
    lines.append("-" * 72)
    for entry in payload.get("by_source") or []:
        lines.append(f"{_text(entry.get('source'))[:32]:<32}"
                     f"{entry.get('total', 0):>8}{entry.get('stale', 0):>8}")
    lines.append("")

    lines.append("stale indicators")
    lines.append(f"{'id':>8}  {'indicator_type':<24}{'source':<20}{'age_days':>10}  fetched_at")
    lines.append("-" * 72)
    for entry in payload.get("stale_indicators") or []:
        lines.append(f"{_text(entry.get('id'))[:8]:>8}  "
                     f"{_text(entry.get('indicator_type'))[:24]:<24}"
                     f"{_text(entry.get('source'))[:20]:<20}"
                     f"{entry.get('age_days', -1):>10}  "
                     f"{entry.get('fetched_at') or '-'}")
    return "\n".join(lines)


def load_indicators(session=None) -> List[dict]:
    """Live read: threat_intel_refs -> plain dicts in the report input shape.
    Uses the app.db session dependency when no session is supplied."""
    if session is None:
        gen = get_session()
        session = next(gen)
        try:
            records = session.query(ThreatIntelRef).all()
            return [{f: getattr(r, f, None) for f in _ROW_FIELDS} for r in records]
        finally:
            gen.close()
    records = session.query(ThreatIntelRef).all()
    return [{f: getattr(r, f, None) for f in _ROW_FIELDS} for r in records]


def report_from_db(now_iso: Optional[str] = None,
                   stale_after_days: int = DEFAULT_STALE_AFTER_DAYS) -> dict:
    """Live ageing report over the app Postgres threat_intel_refs table."""
    now = now_iso or datetime.now(timezone.utc).isoformat()
    return age_threat_intel_indicators(load_indicators(), now, stale_after_days)


def _seed_rows(now: datetime) -> List[dict]:
    """3 synthetic indicators: one 2 days old, one 90 days old, one unknown age."""
    fresh = (now - timedelta(days=2)).isoformat()
    ancient = (now - timedelta(days=90)).isoformat()
    return [
        {"id": 1, "indicator_type": "cve", "indicator_value": "CVE-2026-0001",
         "pulse_id": "p1", "pulse_name": "Fresh Pulse", "pulse_created": None,
         "is_aggregator": False, "source": "otx",
         "source_url": "https://otx.example/p1", "fetched_at": fresh},
        {"id": 2, "indicator_type": "cve", "indicator_value": "CVE-2026-0002",
         "pulse_id": "p2", "pulse_name": "Old Pulse", "pulse_created": None,
         "is_aggregator": True, "source": "otx",
         "source_url": "https://otx.example/p2", "fetched_at": ancient},
        {"id": 3, "indicator_type": "domain", "indicator_value": "evil.example",
         "pulse_id": "p3", "pulse_name": "Unknown Age", "pulse_created": None,
         "is_aggregator": False, "source": "otx",
         "source_url": "https://otx.example/p3", "fetched_at": None},
    ]


def _self_test() -> None:
    now = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    rows = _seed_rows(now)

    payload = age_threat_intel_indicators(rows, now.isoformat())
    assert payload["total"] == 3, payload
    assert payload["stale"] == 2, payload
    assert payload["fresh"] == 1, payload
    assert payload["stale_after_days"] == DEFAULT_STALE_AFTER_DAYS, payload
    assert len(payload["by_type"]) >= 1, payload
    assert len(payload["by_source"]) >= 1, payload

    unknown = [r for r in payload["stale_indicators"] if r["id"] == 3]
    assert unknown and unknown[0]["age_days"] == -1, payload
    assert unknown[0]["fetched_at"] is None, payload
    fresh = [r for r in payload["stale_indicators"] if r["id"] == 1]
    assert not fresh, payload

    types = {e["indicator_type"]: e for e in payload["by_type"]}
    assert types["cve"]["total"] == 2 and types["cve"]["stale"] == 1, payload
    assert types["domain"]["total"] == 1 and types["domain"]["stale"] == 1, payload
    assert types["cve"]["oldest_fetched_at"] is not None, payload

    text = render_report(payload)
    assert isinstance(text, str) and text, payload
    assert "cve" in text and "domain" in text, text

    # deterministic output
    assert age_threat_intel_indicators(rows, now.isoformat()) == payload, payload
    assert render_report(payload) == text

    # edge: empty input + malformed dates never raise
    empty = age_threat_intel_indicators([], now.isoformat())
    assert empty["total"] == 0 and empty["stale"] == 0 and empty["fresh"] == 0, empty
    assert empty["by_type"] == [] and empty["by_source"] == [], empty
    assert empty["stale_indicators"] == [], empty
    assert render_report(empty)

    bad = age_threat_intel_indicators(
        [{"id": 9, "indicator_type": "cve", "indicator_value": "CVE-2026-9999",
          "pulse_id": "p9", "pulse_name": None, "pulse_created": None,
          "is_aggregator": False, "source": "otx", "source_url": None,
          "fetched_at": "not-a-date"}], now.isoformat())
    assert bad["total"] == 1 and bad["stale"] == 1, bad
    assert bad["stale_indicators"][0]["age_days"] == -1, bad

    # live read path: real app model over a local SQLite session
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    ThreatIntelRef.__table__.create(eng)
    s = sessionmaker(bind=eng, autoflush=False, autocommit=False)()
    s.add(ThreatIntelRef(id=1, indicator_type="cve", indicator_value="CVE-2026-1111",
                         pulse_id="pulse-1", pulse_name="P1", source="otx",
                         source_url="https://otx.example/pulse-1"))
    s.commit()
    live_rows = load_indicators(s)
    assert len(live_rows) == 1, live_rows
    assert live_rows[0]["indicator_type"] == "cve", live_rows
    live = age_threat_intel_indicators(live_rows, now.isoformat())
    assert live["total"] == 1, live
    s.close()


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
