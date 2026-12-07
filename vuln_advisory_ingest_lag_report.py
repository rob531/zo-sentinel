"""vuln_advisory_ingest_lag_report.py -- advisory ingest-lag report (READ-ONLY).

Measures how long a vulnerability advisory waited between publication
(published_at) and ingestion (fetched_at), per feed and per severity, so stale
advisory coverage can be evidenced rather than assumed.

Standalone report generator (NO HTTP route):
    build_vuln_advisory_ingest_lag_report(session=None, now=None,
                                         lag_buckets_hours=(1, 24, 168)) -> dict
    main(session=None, now=None) -> int   (prints the per-feed table)

Data access is READ-ONLY through the app SQLAlchemy session (app.db.get_session +
app.models.VulnAdvisory). Only id / feed / severity / published_at / fetched_at /
content_hash are read; vuln_links is never touched. No writes, no network, no
DELETE/DROP/TRUNCATE.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

UNKNOWN_BUCKET = "unknown"
STALE_AFTER_HOURS = 7 * 24.0


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise to a naive UTC datetime (DB columns are naive UTC)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _fmt_hours(hours: float) -> str:
    return str(int(hours)) if float(hours).is_integer() else str(hours)


def _bucket_labels(cuts: Sequence[float]) -> List[str]:
    if not cuts:
        return []
    labels = [f"0-{_fmt_hours(cuts[0])}h"]
    for prev, cur in zip(cuts, cuts[1:]):
        labels.append(f"{_fmt_hours(prev)}-{_fmt_hours(cur)}h")
    labels.append(f">{_fmt_hours(cuts[-1])}h")
    return labels


def _bucket_index(lag_hours: float, cuts: Sequence[float]) -> int:
    for i, cut in enumerate(cuts):
        if lag_hours <= cut:
            return i
    return len(cuts)


def build_vuln_advisory_ingest_lag_report(
    session: Optional[Session] = None,
    now: Optional[datetime] = None,
    lag_buckets_hours: Sequence[float] = (1, 24, 168),
) -> Dict[str, Any]:
    """Build the advisory ingest-lag report.

    session: an open SQLAlchemy Session. When None a session is opened from
    app.db.get_session() (and closed again).
    now: reference datetime used for age math (defaults to utcnow).
    lag_buckets_hours: ascending hour cutoffs defining the lag buckets.
    """
    owns = session is None
    db = session
    if owns:
        db = next(get_session())
    try:
        reference = _naive_utc(now) or datetime.now(timezone.utc).replace(tzinfo=None)
        cuts = sorted(float(c) for c in (lag_buckets_hours or ()))
        labels = _bucket_labels(cuts)

        rows = db.execute(
            select(
                VulnAdvisory.id,
                VulnAdvisory.feed,
                VulnAdvisory.severity,
                VulnAdvisory.published_at,
                VulnAdvisory.fetched_at,
                VulnAdvisory.content_hash,
            )
        ).all()

        total = 0
        bucket_counts = [0] * len(labels)
        unknown_count = 0
        stale_over_7d = 0

        feed_stats: Dict[str, Dict[str, Any]] = {}
        sev_stats: Dict[str, Dict[str, Any]] = {}

        for _id, feed, severity, published_at, fetched_at, content_hash in rows:
            total += 1
            feed_key = feed or "unknown"
            sev_key = severity or "UNKNOWN"

            pub = _naive_utc(published_at)
            fet = _naive_utc(fetched_at)

            if pub is None or fet is None:
                lag_hours = None
            else:
                ref_fetch = fet if fet <= reference else reference
                lag_hours = max(0.0, (ref_fetch - pub).total_seconds() / 3600.0)

            fs = feed_stats.setdefault(feed_key, {"n": 0, "sum": 0.0, "known": 0,
                                                  "max": 0.0, "worst_hash": ""})
            ss = sev_stats.setdefault(sev_key, {"n": 0, "known": 0, "max": 0.0})
            fs["n"] += 1
            ss["n"] += 1

            if lag_hours is None:
                unknown_count += 1
                continue

            fs["known"] += 1
            fs["sum"] += lag_hours
            if lag_hours > fs["max"]:
                fs["max"] = lag_hours
                fs["worst_hash"] = content_hash or ""
            ss["known"] += 1
            if lag_hours > ss["max"]:
                ss["max"] = lag_hours

            bucket_counts[_bucket_index(lag_hours, cuts)] += 1
            if lag_hours > STALE_AFTER_HOURS:
                stale_over_7d += 1

        by_feed = []
        for key in sorted(feed_stats):
            st = feed_stats[key]
            mean = (st["sum"] / st["known"]) if st["known"] else 0.0
            by_feed.append({
                "feed": key,
                "advisory_count": st["n"],
                "max_lag_hours": round(st["max"], 4),
                "mean_lag_hours": round(mean, 4),
                "worst_content_hash": st["worst_hash"],
            })

        by_severity = []
        for key in sorted(sev_stats):
            st = sev_stats[key]
            by_severity.append({
                "severity": key,
                "advisory_count": st["n"],
                "max_lag_hours": round(st["max"], 4),
            })

        by_lag_bucket = [{"bucket": labels[i], "count": bucket_counts[i]}
                         for i in range(len(labels))]
        by_lag_bucket.append({"bucket": UNKNOWN_BUCKET, "count": unknown_count})

        return {
            "generated_at": reference.isoformat(),
            "total_advisories": total,
            "by_feed": by_feed,
            "by_severity": by_severity,
            "by_lag_bucket": by_lag_bucket,
            "stale_over_7d": stale_over_7d,
        }
    finally:
        if owns:
            try:
                db.close()
            except Exception:
                pass


def main(session: Optional[Session] = None,
         now: Optional[datetime] = None) -> int:
    """Run the report against the app DB (read-only) and print the per-feed table."""
    try:
        report = build_vuln_advisory_ingest_lag_report(session, now)
    except Exception as exc:
        print(f"vuln advisory ingest lag report unavailable: {exc}")
        return 1
    print(f"advisories: {report['total_advisories']}  stale_over_7d: {report['stale_over_7d']}")
    print(f"{'feed':<12}{'count':>8}{'max_lag_h':>12}{'mean_lag_h':>12}  worst_content_hash")
    for row in report["by_feed"]:
        print(f"{row['feed']:<12}{row['advisory_count']:>8}"
              f"{row['max_lag_hours']:>12.2f}{row['mean_lag_hours']:>12.2f}"
              f"  {row['worst_content_hash']}")
    print("lag buckets: " + ", ".join(
        f"{b['bucket']}={b['count']}" for b in report["by_lag_bucket"]))
    return 0


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime(2026, 1, 15, 12, 0, 0)

    def _row(adv_id, feed, severity, lag_hours, content_hash):
        published = now - __import__("datetime").timedelta(hours=lag_hours + 2)
        fetched = published + __import__("datetime").timedelta(hours=lag_hours)
        return VulnAdvisory(id=adv_id, feed=feed, severity=severity,
                            source_url=f"https://example.invalid/{adv_id}",
                            published_at=published, fetched_at=fetched,
                            content_hash=content_hash)

    s = TS()
    try:
        s.add(_row("ADV-001", "ghsa", "HIGH", 0.5, "h001"))
        s.add(_row("ADV-002", "ghsa", "MEDIUM", 5.0, "h002"))
        s.add(_row("ADV-003", "ghsa", "LOW", 48.0, "h003"))
        s.add(_row("ADV-007", "ghsa", "HIGH", 100.0, "h007"))
        s.add(_row("ADV-004", "osv", "HIGH", 200.0, "h004"))
        s.add(_row("ADV-005", "osv", "MEDIUM", 2.0, "h005"))
        s.add(_row("ADV-006", "osv", "LOW", 0.25, "h006"))
        s.add(VulnAdvisory(id="ADV-008", feed="osv", severity="MEDIUM",
                           source_url="https://example.invalid/ADV-008",
                           published_at=None, fetched_at=now,
                           content_hash="h008"))
        s.commit()
    finally:
        s.close()

    report = build_vuln_advisory_ingest_lag_report(s, now=now)
    assert report["total_advisories"] == 8, report
    assert len(report["by_feed"]) == 2, report
    assert len(report["by_lag_bucket"]) == 5, report
    buckets = {b["bucket"]: b["count"] for b in report["by_lag_bucket"]}
    assert buckets["unknown"] == 1, report
    assert sum(b["count"] for b in report["by_lag_bucket"]) == 8, report
    assert report["by_feed"][0]["max_lag_hours"] >= 0, report
    assert len(report["by_severity"]) == 3, report
    assert report["stale_over_7d"] == 1, report
    assert buckets["0-1h"] == 2 and buckets["1-24h"] == 2, report
    assert buckets["24-168h"] == 2 and buckets[">168h"] == 1, report
    by_feed = {f["feed"]: f for f in report["by_feed"]}
    assert by_feed["ghsa"]["advisory_count"] == 4, report
    assert by_feed["osv"]["advisory_count"] == 4, report
    assert by_feed["ghsa"]["worst_content_hash"] == "h007", report
    assert abs(by_feed["osv"]["max_lag_hours"] - 200.0) < 1e-6, report
    datetime.fromisoformat(report["generated_at"])

    # edge case: an empty table yields zeroed buckets, no crash
    empty_eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.create_all(empty_eng)
    empty_ts = sessionmaker(bind=empty_eng, autoflush=False, autocommit=False)
    es = empty_ts()
    empty = build_vuln_advisory_ingest_lag_report(es, now=now)
    assert empty["total_advisories"] == 0, empty
    assert empty["by_feed"] == [] and empty["by_severity"] == [], empty
    assert sum(b["count"] for b in empty["by_lag_bucket"]) == 0, empty
    es.close()
    empty_eng.dispose()

    assert main(s, now=now) == 0
    s.close()
    eng.dispose()


if __name__ == "__main__":
    try:
        _self_test()
    except Exception as exc:  # noqa: BLE001 - CI self-test reports, never raises
        print(f"FAIL: {exc!r}")
        raise SystemExit(1)
    print("PASS")
