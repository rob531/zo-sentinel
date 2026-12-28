#!/usr/bin/env python3
"""vuln_link_ageing_report.py -- AGEING report for the CVE->MCP-server linkage layer.

Ages every row of `vuln_links` by the age of `linked_at` and flags links that
are STALE (older than AGE_DAYS) or LOW CONFIDENCE, so operators can see whether
the vulnerability overlay is still trustworthy.

Pure layer (stdlib only, no DB / network / file writes):
    link_age_buckets(rows) -> dict[str, int]
        age bucket -> count. Buckets: "0-7d", "8-30d", "31-90d", "91-365d",
        "365d+", plus "unknown" for rows without a usable linked_at.
    build_report(conn) -> dict
        {"total_links": int,
         "aged_links": int,
         "low_confidence_links": int,
         "buckets": dict[str, int],
         "by_match_basis": dict[str, int],
         "generated_at": str}
        `conn` is either an app SQLAlchemy session (rows are read from
        vuln_links JOIN vuln_advisories) or an iterable of already-loaded rows.
    main(conn=None) -> int
        prints a human-readable summary, returns a process exit code.

Rows are tuples or dicts with the keys: id, advisory_id, server_id,
match_basis, match_confidence, linked_at (+ joined severity when present).
`linked_at` may be a datetime, an ISO-8601 string, or None.

Live read path is READ-ONLY through the app SQLAlchemy session
(app.db.get_session + app.models.VulnLink / app.models.VulnAdvisory).
No writes, no network, no DELETE/DROP/TRUNCATE, no import-time side effects.

Run:  python3 vuln_link_ageing_report.py
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

AGE_DAYS = 90
LOW_CONFIDENCE = 0.5

BUCKETS = ("0-7d", "8-30d", "31-90d", "91-365d", "365d+")
UNKNOWN_BUCKET = "unknown"

# bucket name -> inclusive upper bound in days
_BUCKET_CUTS = ((7, "0-7d"), (30, "8-30d"), (90, "31-90d"), (365, "91-365d"))

_ROW_KEYS = ("id", "advisory_id", "server_id", "match_basis",
             "match_confidence", "linked_at", "severity")


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise a datetime to naive UTC (DB columns are naive UTC)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _parse_ts(value: Any) -> Optional[datetime]:
    """Tolerant timestamp parse: datetime | ISO-8601 str | None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return _naive_utc(value)
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        return _naive_utc(datetime.fromisoformat(raw))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return _naive_utc(datetime.strptime(raw, fmt))
        except ValueError:
            continue
    return None


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    """Read a field from a dict row, a tuple row, or an ORM object."""
    if isinstance(row, dict):
        return row.get(key, default)
    if isinstance(row, (tuple, list)):
        idx = _ROW_KEYS.index(key)
        return row[idx] if idx < len(row) else default
    return getattr(row, key, default)


def _confidence(row: Any) -> float:
    try:
        return float(_row_get(row, "match_confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _bucket_for(age_days: int) -> str:
    for cut, name in _BUCKET_CUTS:
        if age_days <= cut:
            return name
    return "365d+"


def link_age_buckets(rows: Iterable[Any]) -> Dict[str, int]:
    """Pure: link rows -> age bucket -> count.

    Rows with a missing/unparseable linked_at land in the "unknown" bucket.
    The returned dict always carries every standard bucket key.
    """
    counts: Counter = Counter()
    for row in rows or []:
        linked_at = _parse_ts(_row_get(row, "linked_at"))
        if linked_at is None:
            counts[UNKNOWN_BUCKET] += 1
            continue
        age_days = (datetime.now(timezone.utc).replace(tzinfo=None) - linked_at).days
        if age_days < 0:
            age_days = 0
        counts[_bucket_for(age_days)] += 1
    out: Dict[str, int] = {name: int(counts.get(name, 0)) for name in BUCKETS}
    out[UNKNOWN_BUCKET] = int(counts.get(UNKNOWN_BUCKET, 0))
    return out


def _fetch_rows(db: Session) -> List[Dict[str, Any]]:
    """Read-only: vuln_links LEFT JOIN vuln_advisories -> report row dicts."""
    stmt = (
        select(
            VulnLink.id,
            VulnLink.advisory_id,
            VulnLink.server_id,
            VulnLink.match_basis,
            VulnLink.match_confidence,
            VulnLink.linked_at,
            VulnAdvisory.severity,
        )
        .select_from(VulnLink)
        .outerjoin(VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id)
    )
    out: List[Dict[str, Any]] = []
    for row in db.execute(stmt).all():
        link_id, advisory_id, server_id, basis, confidence, linked_at, severity = row
        out.append({
            "id": link_id,
            "advisory_id": advisory_id,
            "server_id": server_id,
            "match_basis": basis or "unknown",
            "match_confidence": float(confidence or 0.0),
            "linked_at": linked_at,
            "severity": severity,
        })
    return out


def _load_rows(conn: Any) -> List[Any]:
    """Accept a session, an iterable of rows, or None (live app session)."""
    if conn is None:
        db = next(get_session())
        try:
            return _fetch_rows(db)
        finally:
            try:
                db.close()
            except Exception:
                pass
    if hasattr(conn, "execute"):
        return _fetch_rows(conn)
    return list(conn)


def build_report(conn: Any) -> Dict[str, Any]:
    """Build the ageing report dict.

    conn: app SQLAlchemy session, or an iterable of link rows.
    """
    rows = _load_rows(conn)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    total = len(rows)
    aged = 0
    low_conf = 0
    basis_counts: Counter = Counter()
    bucket_counts: Counter = Counter()

    for row in rows:
        basis = str(_row_get(row, "match_basis") or "unknown")
        basis_counts[basis] += 1
        if _confidence(row) < LOW_CONFIDENCE:
            low_conf += 1
        linked_at = _parse_ts(_row_get(row, "linked_at"))
        if linked_at is None:
            bucket_counts[UNKNOWN_BUCKET] += 1
            continue
        age_days = (now - linked_at).days
        if age_days < 0:
            age_days = 0
        bucket_counts[_bucket_for(age_days)] += 1
        if age_days > AGE_DAYS:
            aged += 1

    buckets: Dict[str, int] = {name: int(bucket_counts.get(name, 0)) for name in BUCKETS}
    buckets[UNKNOWN_BUCKET] = int(bucket_counts.get(UNKNOWN_BUCKET, 0))

    return {
        "total_links": total,
        "aged_links": aged,
        "low_confidence_links": low_conf,
        "buckets": buckets,
        "by_match_basis": {k: int(v) for k, v in sorted(basis_counts.items())},
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _render(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("VULN LINK AGEING REPORT")
    lines.append("=" * 56)
    lines.append(f"generated at     : {report.get('generated_at')}")
    lines.append(f"total links      : {report.get('total_links', 0)}")
    lines.append(f"aged links (> {AGE_DAYS}d): {report.get('aged_links', 0)}")
    lines.append(f"low confidence   : {report.get('low_confidence_links', 0)}"
                 f" (< {LOW_CONFIDENCE})")
    lines.append("")
    lines.append(f"{'bucket':<12}{'count':>8}")
    lines.append("-" * 56)
    buckets = report.get("buckets") or {}
    for name in list(BUCKETS) + [UNKNOWN_BUCKET]:
        lines.append(f"{name:<12}{int(buckets.get(name, 0)):>8}")
    lines.append("")
    lines.append(f"{'match basis':<24}{'count':>8}")
    lines.append("-" * 56)
    for name, count in (report.get("by_match_basis") or {}).items():
        lines.append(f"{name:<24}{int(count):>8}")
    return "\n".join(lines)


def main(conn: Any = None) -> int:
    """Print the ageing summary. Returns 0 on success, 1 on failure."""
    try:
        report = build_report(conn)
    except Exception as exc:  # unreachable DB / missing table -> report, never raise
        print(f"vuln link ageing report unavailable: {exc}")
        return 1
    print(_render(report))
    return 0


def _synthetic_rows() -> List[dict]:
    """5 rows: 2 fresh, 1 aged, 1 low-confidence, 1 with linked_at None."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def _ago(days: int) -> str:
        return (now - timedelta(days=days)).isoformat()

    return [
        {"id": 1, "advisory_id": "CVE-2026-0001", "server_id": "srv1",
         "match_basis": "repo_exact", "match_confidence": 1.0,
         "linked_at": _ago(2), "severity": "HIGH"},
        {"id": 2, "advisory_id": "CVE-2026-0002", "server_id": "srv2",
         "match_basis": "package_exact", "match_confidence": 0.9,
         "linked_at": _ago(20), "severity": "MEDIUM"},
        {"id": 3, "advisory_id": "CVE-2026-0003", "server_id": "srv3",
         "match_basis": "repo_exact", "match_confidence": 1.0,
         "linked_at": _ago(200), "severity": "CRITICAL"},
        {"id": 4, "advisory_id": "CVE-2026-0004", "server_id": "srv4",
         "match_basis": "package_exact", "match_confidence": 0.2,
         "linked_at": _ago(5), "severity": "LOW"},
        {"id": 5, "advisory_id": "CVE-2026-0005", "server_id": "srv5",
         "match_basis": "repo_exact", "match_confidence": 1.0,
         "linked_at": None, "severity": "UNKNOWN"},
    ]


def _self_test() -> None:
    rows = _synthetic_rows()

    report = build_report(rows)
    assert report["total_links"] == 5, report
    assert report["aged_links"] >= 1, report
    assert report["low_confidence_links"] >= 1, report
    buckets = report["buckets"]
    for key in ("0-7d", "8-30d", "31-90d", "91-365d", "365d+"):
        assert key in buckets, buckets
    assert buckets["unknown"] == 1, buckets
    assert buckets["0-7d"] == 2, buckets      # 2d + 5d
    assert buckets["8-30d"] == 1, buckets     # 20d
    assert buckets["91-365d"] == 1, buckets   # 200d
    assert report["by_match_basis"]["repo_exact"] == 3, report
    assert report["by_match_basis"]["package_exact"] == 2, report
    assert isinstance(report["generated_at"], str) and report["generated_at"], report

    # link_age_buckets agrees with the report and never raises on None linked_at
    lb = link_age_buckets(rows)
    assert lb["unknown"] == 1, lb
    assert sum(lb.values()) == 5, lb
    assert link_age_buckets([]) == {b: 0 for b in list(BUCKETS) + [UNKNOWN_BUCKET]}, lb
    assert link_age_buckets([{"linked_at": None}])["unknown"] == 1

    # tuple rows work the same way
    tuple_rows = [
        (1, "CVE-2026-0001", "srv1", "repo_exact", 1.0,
         (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)).isoformat(), "HIGH"),
        (2, "CVE-2026-0002", "srv2", "repo_exact", 0.1, None, None),
    ]
    t_report = build_report(tuple_rows)
    assert t_report["total_links"] == 2, t_report
    assert t_report["low_confidence_links"] == 1, t_report
    assert t_report["buckets"]["unknown"] == 1, t_report

    # main() against the synthetic rows prints and returns 0
    assert main(rows) == 0

    # live read path over the REAL app models on a local SQLite session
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
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        s.add(VulnAdvisory(id="ADV-1", feed="ghsa", severity="HIGH",
                            source_url="https://example.invalid/ADV-1",
                            published_at=now - timedelta(days=5)))
        s.add(VulnLink(id=1, advisory_id="ADV-1", server_id="srv1",
                       match_basis="repo_exact", match_value="github/example/one",
                       match_confidence=1.0, linked_at=now - timedelta(days=3)))
        s.add(VulnLink(id=2, advisory_id="ADV-1", server_id="srv2",
                       match_basis="package_exact", match_value="pkg-one",
                       match_confidence=0.3, linked_at=now - timedelta(days=400)))
        s.commit()

        live_rows = _fetch_rows(s)
        assert len(live_rows) == 2, live_rows
        live = build_report(live_rows)
        assert live["total_links"] == 2, live
        assert live["aged_links"] == 1, live
        assert live["low_confidence_links"] == 1, live
        assert live["buckets"]["0-7d"] == 1, live
        assert live["buckets"]["365d+"] == 1, live
        assert live["by_match_basis"]["repo_exact"] == 1, live
        assert main(live_rows) == 0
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
