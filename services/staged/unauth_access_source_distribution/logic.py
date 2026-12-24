"""logic.py -- source-distribution computation over the real unauth-access data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _utc_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return None


def _iso_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value)


def source_distribution(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Return unauth-access row, source, value, and stale-row aggregates."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.source,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.updated_at,
        )
    ).all()

    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    total_rows = len(rows)
    server_ids = {row.server_id for row in rows if row.server_id is not None}

    source_groups: Dict[str, Dict[str, Any]] = {}
    value_counts: Dict[str, int] = {}
    stale_rows = 0

    for row in rows:
        source = row.source if row.source is not None else "unknown"
        source = str(source)
        value = row.unauth_access if row.unauth_access is not None else "unknown"
        value = str(value)

        group = source_groups.setdefault(
            source,
            {"rows": 0, "servers": set(), "last_updated": None},
        )
        group["rows"] += 1
        if row.server_id is not None:
            group["servers"].add(row.server_id)

        updated = _utc_timestamp(row.updated_at)
        if updated is not None:
            current = _utc_timestamp(group["last_updated"])
            if current is None or updated > current:
                group["last_updated"] = row.updated_at
            if updated < cutoff:
                stale_rows += 1

        value_counts[value] = value_counts.get(value, 0) + 1

    by_source: List[Dict[str, Any]] = []
    for source, group in source_groups.items():
        by_source.append(
            {
                "source": source,
                "rows": int(group["rows"]),
                "servers": len(group["servers"]),
                "last_updated": _iso_timestamp(group["last_updated"]),
            }
        )

    by_value = [
        {"unauth_access": value, "count": count}
        for value, count in value_counts.items()
    ]

    return {
        "total_rows": int(total_rows),
        "distinct_servers": len(server_ids),
        "by_source": by_source,
        "by_value": by_value,
        "stale_rows": int(stale_rows),
    }


def compute_source_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Compatibility alias for the source-distribution computation."""
    return source_distribution(db)


def get_source_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Compatibility alias for consumers using a getter naming convention."""
    return source_distribution(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    test_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/unauth-access/source-distribution")
    def source_distribution_endpoint(
        result: Dict[str, Any] = Depends(get_source_distribution),
    ) -> Dict[str, Any]:
        return result

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="self-test-1",
                    source="registry",
                    unauth_access="allowed",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="self-test-2",
                    source="registry",
                    unauth_access="blocked",
                    updated_at=now - timedelta(days=1),
                ),
                McpUnauthAccess(
                    server_id="self-test-3",
                    source="probe",
                    unauth_access="allowed",
                    updated_at=now - timedelta(days=30),
                ),
            ]
        )
        session.commit()
        result = source_distribution(session)

    assert result["total_rows"] == 3
    assert result["distinct_servers"] == 3
    assert len(result["by_source"]) == 2
    assert result["stale_rows"] == 1
    print("PASS")