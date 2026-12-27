#!/usr/bin/env python3
"""vuln_advisory_ageing_report.py -- advisory corpus AGEING report (READ-ONLY).

Summarises how old the vulnerability advisory corpus is: advisories from
`vuln_advisories` are bucketed by the age of `published_at` into the bands
0-30d / 31-90d / 91-180d / 181-365d / >365d, with per-severity counts, so the
freshness of the threat-intel layer is visible.

Pure layer (no DB, no network, no file writes):
    compute_bands(rows: list[dict], now: datetime) -> dict
        {"total": int,
         "bands": [{"band": str, "count": int}, ...],
         "by_severity": [{"severity": str, "count": int}, ...]}
    render_report(rows: list[dict], now: datetime) -> str
        plain-text table: one header line + one line per band.

`rows` are dicts with "published_at" (ISO-8601 string or datetime) and
"severity" (str). A row whose published_at is missing or unparseable lands in
the "(unknown)" band and is NOT counted in by_severity (only rows with a
parseable age have a known severity cohort).

Live read path (READ-ONLY, app Postgres):
    load_advisories(session=None) -> list[dict]
    report_from_db(now=None) -> dict
    main(session=None, now=None) -> int

Data access is READ-ONLY through the app SQLAlchemy session (app.db.get_session
+ app.models.VulnAdvisory). No writes, no network, no DELETE/DROP/TRUNCATE.

Run:  python3 vuln_advisory_ageing_report.py
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

BANDS = ("0-30d", "31-90d", "91-180d", "181-365d", ">365d")
UNKNOWN_BAND = "(unknown)"
UNKNOWN_SEVERITY = "UNKNOWN"

# band name -> inclusive upper bound in days
_BAND_CUTS = ((30, "0-30d"), (90, "31-90d"), (180, "91-180d"),
              (365, "181-365d"))


class _CountEntry(dict):
    """dict with a .count attribute so both entry["count"] and entry.count work."""

    @property
    def count(self) -> int:
        return int(self.get("count", 0))


class _Items(list):
    """list that also supports lookup by name (items["0-30d"])."""

    _KEY = ""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            for item in list.__iter__(self):
                if item.get(self._KEY) == key:
                    return item
            raise KeyError(key)
        return list.__getitem__(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default


class _Bands(_Items):
    _KEY = "band"


class _Severities(_Items):
    _KEY = "severity"


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise to a naive UTC datetime (DB columns are naive UTC)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _parse_ts(value: Any) -> Optional[datetime]:
    """Tolerant timestamp parse: datetime or ISO-8601 string. None = unknown."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return _naive_utc(value)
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
    return _naive_utc(dt)


def _band_for(age_days: int) -> str:
    """age in whole days -> band name."""
    for cut, name in _BAND_CUTS:
        if age_days <= cut:
            return name
    return ">365d"


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def compute_bands(rows: List[dict], now: datetime) -> Dict[str, Any]:
    """Pure: advisory dicts -> age-band report.

    rows: dicts with "published_at" (ISO-8601 string or datetime) and
    "severity" (str). The input list is never mutated.
    now: reference datetime for the age math (naive UTC assumed).
    """
    reference = _naive_utc(now) or datetime.now(timezone.utc).replace(tzinfo=None)

    band_counts: Counter = Counter()
    severity_counts: Counter = Counter()
    total = 0

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        total += 1
        published = _parse_ts(row.get("published_at"))
        if published is None:
            band_counts[UNKNOWN_BAND] += 1
            continue
        age_days = (reference - published).days
        if age_days < 0:
            age_days = 0
        band_counts[_band_for(age_days)] += 1
        severity_counts[_text(row.get("severity")).upper() or UNKNOWN_SEVERITY] += 1

    bands = _Bands()
    for name in list(BANDS) + [UNKNOWN_BAND]:
        bands.append(_CountEntry(band=name, count=int(band_counts.get(name, 0))))

    by_severity = _Severities()
    for name in sorted(severity_counts):
        by_severity.append(_CountEntry(severity=name,
                                       count=int(severity_counts[name])))

    return {
        "total": total,
        "bands": bands,
        "by_severity": by_severity,
    }


def render_report(rows: List[dict], now: datetime) -> str:
    """Pure: advisory dicts -> fixed-width plain-text ageing table."""
    payload = compute_bands(rows, now)
    lines: List[str] = []
    lines.append("VULN ADVISORY AGEING REPORT")
    lines.append("=" * 56)
    lines.append(f"reference time : {_naive_utc(now).isoformat() if now else '-'}")
    lines.append(f"total advisories: {payload['total']}")
    lines.append("")
    lines.append(f"{'band':<12}{'count':>8}")
    lines.append("-" * 56)
    for entry in payload["bands"]:
        lines.append(f"{entry['band']:<12}{entry['count']:>8}")
    lines.append("")
    lines.append(f"{'severity':<12}{'count':>8}")
    lines.append("-" * 56)
    for entry in payload["by_severity"]:
        lines.append(f"{entry['severity']:<12}{entry['count']:>8}")
    return "\n".join(lines)


def load_advisories(session: Optional[Session] = None) -> List[dict]:
    """Live read: vuln_advisories -> plain dicts in the report input shape."""
    owns = session is None
    db = session
    if owns:
        db = next(get_session())
    try:
        rows = db.execute(
            select(VulnAdvisory.published_at, VulnAdvisory.severity)
        ).all()
        return [{"published_at": published_at, "severity": severity}
                for published_at, severity in rows]
    finally:
        if owns:
            try:
                db.close()
            except Exception:
                pass


def report_from_db(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Live ageing report over the app Postgres vuln_advisories table."""
    reference = _naive_utc(now) or datetime.now(timezone.utc).replace(tzinfo=None)
    return compute_bands(load_advisories(), reference)


def main(session: Optional[Session] = None, now: Optional[datetime] = None) -> int:
    """Print the ageing table for the live corpus (read-only)."""
    reference = _naive_utc(now) or datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        rows = load_advisories(session)
    except Exception as exc:
        print(f"vuln advisory ageing report unavailable: {exc}")
        return 1
    print(render_report(rows, reference))
    return 0


def _synthetic_rows(now: datetime) -> List[dict]:
    """6 rows: 10/60/120/200/500 days old + one malformed published_at."""
    from datetime import timedelta

    def _ago(days: int) -> str:
        return (now - timedelta(days=days)).isoformat()

    return [
        {"published_at": _ago(10), "severity": "CRITICAL"},
        {"published_at": _ago(60), "severity": "HIGH"},
        {"published_at": _ago(120), "severity": "MEDIUM"},
        {"published_at": _ago(200), "severity": "LOW"},
        {"published_at": _ago(500), "severity": "CRITICAL"},
        {"published_at": "not-a-date", "severity": "HIGH"},
    ]


def _self_test() -> None:
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    now = datetime(2026, 12, 26, 12, 0, 0)
    rows = _synthetic_rows(now)

    payload = compute_bands(rows, now)
    bands = payload["bands"]
    by_severity = payload["by_severity"]

    assert payload["total"] == 6, payload
    assert bands["0-30d"].count == 1, payload
    assert bands["31-90d"].count == 1, payload
    assert bands["91-180d"].count == 1, payload
    assert bands["181-365d"].count == 1, payload
    assert bands[">365d"].count == 1, payload
    assert bands[UNKNOWN_BAND].count == 1, payload
    assert bands["0-30d"]["count"] == 1, payload
    assert sum(e["count"] for e in bands) == 6, payload
    # only rows with a parseable published_at count toward severity
    assert sum(e["count"] for e in by_severity) == 5, payload
    assert by_severity["CRITICAL"].count == 2, payload
    assert by_severity["HIGH"].count == 1, payload
    assert by_severity["MEDIUM"].count == 1, payload
    assert by_severity["LOW"].count == 1, payload

    text = render_report(rows, now)
    assert isinstance(text, str) and text, payload
    assert "0-30d" in text, text
    assert ">365d" in text, text
    assert UNKNOWN_BAND in text, text
    assert text.splitlines()[0].startswith("VULN ADVISORY AGEING REPORT"), text

    # deterministic
    assert compute_bands(rows, now) == payload, payload
    assert render_report(rows, now) == text

    # edge cases: empty input, missing published_at, datetime input, future date
    empty = compute_bands([], now)
    assert empty["total"] == 0, empty
    assert sum(e["count"] for e in empty["bands"]) == 0, empty
    assert empty["by_severity"] == [], empty
    assert render_report([], now)

    missing = compute_bands([{"severity": "HIGH"}], now)
    assert missing["bands"][UNKNOWN_BAND].count == 1, missing
    assert sum(e["count"] for e in missing["by_severity"]) == 0, missing

    dt_rows = [{"published_at": now - timedelta(days=5), "severity": "LOW"},
               {"published_at": now + timedelta(days=5), "severity": "LOW"}]
    future = compute_bands(dt_rows, now)
    assert future["bands"]["0-30d"].count == 2, future

    # live read path over a real app model on a local SQLite session
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    try:
        s.add(VulnAdvisory(id="ADV-001", feed="ghsa", severity="CRITICAL",
                            source_url="https://example.invalid/ADV-001",
                            published_at=now - timedelta(days=5)))
        s.add(VulnAdvisory(id="ADV-002", feed="osv", severity="LOW",
                            source_url="https://example.invalid/ADV-002",
                            published_at=now - timedelta(days=400)))
        s.add(VulnAdvisory(id="ADV-003", feed="osv", severity="HIGH",
                            source_url="https://example.invalid/ADV-003",
                            published_at=None))
        s.commit()

        live_rows = load_advisories(s)
        assert len(live_rows) == 3, live_rows
        live = compute_bands(live_rows, now)
        assert live["total"] == 3, live
        assert live["bands"]["0-30d"].count == 1, live
        assert live["bands"][">365d"].count == 1, live
        assert live["bands"][UNKNOWN_BAND].count == 1, live
        assert sum(e["count"] for e in live["by_severity"]) == 2, live
        assert main(s, now=now) == 0
    finally:
        s.close()
        eng.dispose()


if __name__ == "__main__":
    try:
        _self_test()
    except Exception as exc:  # noqa: BLE001 - CI self-test reports, never raises
        print(f"FAIL: {exc!r}")
        raise SystemExit(1)
    print("PASS")
