"""Data and computation layer for unauthenticated-access ageing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


class BucketCount(BaseModel):
    bucket: str
    count: int
    servers: List[str]


class SourceCount(BaseModel):
    source: str
    count: int


class OrphanCount(BaseModel):
    count: int
    server_ids: List[str]


class AccessAgeingResponse(BaseModel):
    days: int
    buckets: List[BucketCount]
    by_source: List[SourceCount]
    orphans: OrphanCount
    total: int


router = APIRouter()


def _normalise_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def access_ageing_report(
    db: Session,
    days: int = 90,
    limit: int = 1000,
    source: Optional[str] = None,
) -> AccessAgeingResponse:
    """Build an access-ageing report from the real application tables."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    statement = (
        select(
            McpUnauthAccess.server_id.label("server_id"),
            McpUnauthAccess.source.label("source"),
            McpUnauthAccess.updated_at.label("updated_at"),
            McpServerRegistry.server_id.label("registry_server_id"),
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .where(McpUnauthAccess.updated_at >= cutoff)
        .order_by(McpUnauthAccess.updated_at.asc(), McpUnauthAccess.server_id.asc())
        .limit(limit)
    )
    if source is not None:
        statement = statement.where(McpUnauthAccess.source == source)

    rows = db.execute(statement).all()

    bucket_servers: Dict[str, List[str]] = {
        "0-7": [],
        "8-30": [],
        "31-90": [],
        "91+": [],
    }
    source_counts: Dict[str, int] = {}
    orphan_server_ids: List[str] = []

    for row in rows:
        server_id = str(row.server_id)
        updated_at = _normalise_timestamp(row.updated_at)
        age_days = max(0, (now - updated_at).days)

        if age_days <= 7:
            bucket = "0-7"
        elif age_days <= 30:
            bucket = "8-30"
        elif age_days <= 90:
            bucket = "31-90"
        else:
            bucket = "91+"
        bucket_servers[bucket].append(server_id)

        source_name = row.source or "unknown"
        source_counts[source_name] = source_counts.get(source_name, 0) + 1

        if row.registry_server_id is None:
            orphan_server_ids.append(server_id)

    return AccessAgeingResponse(
        days=days,
        buckets=[
            BucketCount(
                bucket=bucket,
                count=len(servers),
                servers=sorted(servers),
            )
            for bucket, servers in bucket_servers.items()
        ],
        by_source=[
            SourceCount(source=source_name, count=count)
            for source_name, count in sorted(source_counts.items())
        ],
        orphans=OrphanCount(
            count=len(orphan_server_ids),
            server_ids=sorted(orphan_server_ids),
        ),
        total=len(rows),
    )


@router.get(
    "/api/unauth/access-ageing",
    response_model=AccessAgeingResponse,
)
def get_access_ageing(
    days: int = Query(default=90, ge=1),
    limit: int = Query(default=1000, ge=1, le=10000),
    source: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> AccessAgeingResponse:
    """Report how long unauthenticated-access records have been exposed."""
    return access_ageing_report(db, days=days, limit=limit, source=source)


if __name__ == "__main__":
    from datetime import datetime as datetime_class
    from datetime import timezone as timezone_class

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(test_engine)
    McpUnauthAccess.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    fixed_now = datetime_class.now(timezone_class.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-current", name="Current server"),
                McpServerRegistry(server_id="server-old", name="Old server"),
                McpUnauthAccess(
                    server_id="server-current",
                    url="https://current.example/mcp",
                    unauth_access=True,
                    source="probe",
                    updated_at=fixed_now,
                ),
                McpUnauthAccess(
                    server_id="server-old",
                    url="https://old.example/mcp",
                    unauth_access=True,
                    source="scan",
                    updated_at=fixed_now - timedelta(days=40),
                ),
                McpUnauthAccess(
                    server_id="server-orphan",
                    url="https://orphan.example/mcp",
                    unauth_access=True,
                    source="scan",
                    updated_at=fixed_now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/unauth/access-ageing",
            params={"days": 90, "limit": 100},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        buckets = {item["bucket"]: item for item in payload["buckets"]}
        assert buckets["31-90"]["count"] == 1
        assert buckets["31-90"]["servers"] == ["server-old"]
        assert payload["orphans"]["count"] == 1
        assert payload["orphans"]["server_ids"] == ["server-orphan"]

    print("PASS")