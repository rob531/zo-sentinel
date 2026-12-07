"""mcp_unauth_access_staleness_report.py -- read-only staleness report for the
unauthenticated-access evidence table (mcp_unauth_access).

Quantifies how OLD the unauth-access evidence is, by age bucket and by source, so
the dashboard can tell users when an "unassayed" finding is simply stale data
rather than a fresh negative result.

Reads the REAL app data layer (app.db / app.models) -- SELECT only, no writes to
any mcp_* or core table, no network, no HTTP route.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session  # noqa: F401  (real data-layer seam)
from app.models import McpUnauthAccess  # noqa: F401

DEFAULT_BUCKETS_DAYS = (7, 30, 90)
UNKNOWN_BUCKET = "unknown"
UNKNOWN_SOURCE = "unknown"


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise a DB timestamp to an aware UTC datetime (sqlite returns naive)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _cuts(buckets_days: Sequence[int]) -> list[int]:
    return sorted({int(d) for d in (buckets_days or ()) if int(d) >= 0})


def _bucket_labels(cuts: Sequence[int]) -> list[str]:
    """Age-bucket labels for the given ascending day cutoffs."""
    labels: list[str] = []
    prev = 0
    for c in cuts:
        labels.append(f"{prev}-{c}d" if prev == 0 else f"{prev + 1}-{c}d")
        prev = c
    labels.append(f">{prev}d")
    return labels


def _bucket_of(age_days: float, cuts: Sequence[int], labels: Sequence[str]) -> str:
    for c, label in zip(cuts, labels):
        if age_days <= c:
            return label
    return labels[-1]


def _source_of(value: Optional[str]) -> str:
    text_ = (value or "").strip()
    return text_ or UNKNOWN_SOURCE


def build_unauth_access_staleness_report(session=None,
                                         now: Optional[datetime] = None,
                                         buckets_days: Sequence[int] = DEFAULT_BUCKETS_DAYS
                                         ) -> dict:
    """Age-bucket + per-source staleness breakdown of mcp_unauth_access.

    Reads ONLY server_id, url, unauth_access, source, updated_at.
    Rows with NULL updated_at land in the 'unknown' bucket; rows with a NULL or
    empty url are counted in servers_with_null_url (never dropped).
    """
    now = _utc(now) or datetime.now(timezone.utc)
    cuts = _cuts(buckets_days)
    labels = _bucket_labels(cuts)

    own_session = session is None
    db: Session = SessionLocal() if own_session else session
    try:
        rows = db.execute(
            select(
                McpUnauthAccess.server_id,
                McpUnauthAccess.url,
                McpUnauthAccess.unauth_access,
                McpUnauthAccess.source,
                McpUnauthAccess.updated_at,
            )
        ).all()
    finally:
        if own_session:
            db.close()

    counts = {label: 0 for label in labels}
    counts[UNKNOWN_BUCKET] = 0
    stale_over_90d = 0
    servers_with_null_url = 0

    sources: dict[str, dict] = {}
    for server_id, url, unauth_access, source, updated_at in rows:
        ts = _utc(updated_at)
        if ts is None:
            counts[UNKNOWN_BUCKET] += 1
        else:
            age_days = (now - ts).total_seconds() / 86400.0
            label = _bucket_of(age_days, cuts, labels)
            counts[label] += 1
            if label == labels[-1]:
                stale_over_90d += 1

        if url is None or not str(url).strip():
            servers_with_null_url += 1

        src = _source_of(source)
        entry = sources.setdefault(src, {"row_count": 0, "oldest": None, "newest": None})
        entry["row_count"] += 1
        if ts is not None:
            if entry["oldest"] is None or ts < entry["oldest"]:
                entry["oldest"] = ts
            if entry["newest"] is None or ts > entry["newest"]:
                entry["newest"] = ts

    by_bucket = [{"bucket": label, "row_count": counts[label]} for label in labels]
    by_bucket.append({"bucket": UNKNOWN_BUCKET, "row_count": counts[UNKNOWN_BUCKET]})

    by_source = [
        {
            "source": src,
            "row_count": entry["row_count"],
            "oldest_updated_at": entry["oldest"].isoformat() if entry["oldest"] else None,
            "newest_updated_at": entry["newest"].isoformat() if entry["newest"] else None,
        }
        for src, entry in sorted(sources.items())
    ]

    return {
        "generated_at": now.isoformat(),
        "total_rows": len(rows),
        "by_bucket": by_bucket,
        "by_source": by_source,
        "stale_over_90d": stale_over_90d,
        "servers_with_null_url": servers_with_null_url,
    }


def _print_report(report: dict) -> None:
    print(f"{'bucket':<10} {'rows':>6}")
    for b in report["by_bucket"]:
        print(f"{b['bucket']:<10} {b['row_count']:>6}")
    print()
    print(f"{'source':<16} {'rows':>6}  {'oldest':<28} newest")
    for s in report["by_source"]:
        print(f"{s['source']:<16} {s['row_count']:>6}  "
              f"{str(s['oldest_updated_at']):<28} {s['newest_updated_at']}")
    print()
    print(f"total_rows={report['total_rows']} "
          f"stale_over_90d={report['stale_over_90d']} "
          f"servers_with_null_url={report['servers_with_null_url']} "
          f"generated_at={report['generated_at']}")


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base = McpUnauthAccess.metadata
    Base.create_all(eng, tables=[McpUnauthAccess.__table__])
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)

    s = TS()
    s.add(McpUnauthAccess(server_id="s1", url="https://example.com/1",
                          unauth_access="OPEN_EXEC", source="live_probe",
                          updated_at=NOW - timedelta(days=1)))
    s.add(McpUnauthAccess(server_id="s2", url="https://example.com/2",
                          unauth_access="GATED", source="live_probe",
                          updated_at=NOW - timedelta(days=7)))
    s.add(McpUnauthAccess(server_id="s3", url="https://example.com/3",
                          unauth_access="OPEN_BENIGN", source="registry_scan",
                          updated_at=NOW - timedelta(days=8)))
    s.add(McpUnauthAccess(server_id="s4", url="https://example.com/4",
                          unauth_access="OPEN", source="registry_scan",
                          updated_at=NOW - timedelta(days=30)))
    s.add(McpUnauthAccess(server_id="s5", url="https://example.com/5",
                          unauth_access="GATED", source="registry_scan",
                          updated_at=NOW - timedelta(days=31)))
    s.add(McpUnauthAccess(server_id="s6", url="https://example.com/6",
                          unauth_access="OPEN", source="archive",
                          updated_at=NOW - timedelta(days=91)))
    s.add(McpUnauthAccess(server_id="s7", url=None,
                          unauth_access="GATED", source="archive",
                          updated_at=NOW - timedelta(days=2)))
    s.commit()
    # updated_at has a server default, so a NULL must be forced explicitly.
    s.execute(text("UPDATE mcp_unauth_access SET updated_at = NULL "
                   "WHERE server_id = 's7'"))
    s.commit()

    report = build_unauth_access_staleness_report(session=s, now=NOW)
    _print_report(report)

    assert report["total_rows"] == 7, report
    assert len(report["by_bucket"]) == 5, report
    by_bucket = {b["bucket"]: b["row_count"] for b in report["by_bucket"]}
    assert by_bucket["unknown"] == 1, report
    assert by_bucket["0-7d"] == 2, report
    assert by_bucket["8-30d"] == 2, report
    assert by_bucket["31-90d"] == 1, report
    assert by_bucket[">90d"] == 1, report
    assert sum(b["row_count"] for b in report["by_bucket"]) == 7, report
    assert report["servers_with_null_url"] == 1, report
    assert report["stale_over_90d"] == 1, report
    assert len(report["by_source"]) == 3, report
    src = {x["source"]: x for x in report["by_source"]}
    assert src["archive"]["row_count"] == 2, report
    assert src["live_probe"]["oldest_updated_at"], report
    assert src["live_probe"]["newest_updated_at"], report
    assert report["generated_at"] == NOW.isoformat(), report

    # edge case: empty table
    s.query(McpUnauthAccess).delete()
    s.commit()
    empty = build_unauth_access_staleness_report(session=s, now=NOW)
    assert empty["total_rows"] == 0, empty
    assert sum(b["row_count"] for b in empty["by_bucket"]) == 0, empty
    assert empty["by_source"] == [], empty
    assert empty["servers_with_null_url"] == 0, empty
    s.close()

    print("PASS")
