from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

try:
    from .logic import observation_age_report
except ImportError:
    try:
        from .logic import get_observation_age as observation_age_report
    except ImportError:
        observation_age_report = None

router = APIRouter(prefix="/api/tools", tags=["tool-snapshot-observation-age"])

BucketName = Literal["0-1d", "1-7d", "7-30d", "30d+"]


class ObservationAgeBucket(BaseModel):
    bucket: BucketName
    servers: int
    pct: float


class ObservationAgeSource(BaseModel):
    source: str | None
    servers: int
    stale_servers: int
    stale_rate: float


class ObservationAgeResponse(BaseModel):
    days: int
    window_start: datetime
    servers_observed: int
    servers_stale: int
    stale_rate: float
    buckets: list[ObservationAgeBucket]
    per_source: list[ObservationAgeSource]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _build_observation_age_report(
    db: Session, days: int = 30, source: str | None = None
) -> dict:
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(days=days)

    statement = select(
        McpToolListSnapshot.source,
        McpToolListSnapshot.server_id,
        func.max(McpToolListSnapshot.observed_at),
    )
    if source is not None:
        statement = statement.where(McpToolListSnapshot.source == source)
    statement = statement.group_by(
        McpToolListSnapshot.source, McpToolListSnapshot.server_id
    )

    server_latest: dict[object, datetime] = {}
    source_latest: dict[str | None, dict[object, datetime]] = {}

    for row_source, server_id, observed_at in db.execute(statement):
        observed = _as_utc(observed_at)
        previous = server_latest.get(server_id)
        if previous is None or observed > previous:
            server_latest[server_id] = observed
        source_latest.setdefault(row_source, {})[server_id] = observed

    bucket_counts = {"0-1d": 0, "1-7d": 0, "7-30d": 0, "30d+": 0}
    stale_servers = 0

    for observed in server_latest.values():
        age_days = max(0.0, (now - observed).total_seconds() / 86400)
        if age_days < 1:
            bucket_counts["0-1d"] += 1
        elif age_days < 7:
            bucket_counts["1-7d"] += 1
        elif age_days < 30:
            bucket_counts["7-30d"] += 1
        else:
            bucket_counts["30d+"] += 1
        if age_days > days:
            stale_servers += 1

    servers_observed = len(server_latest)
    stale_rate = stale_servers / servers_observed if servers_observed else 0.0

    per_source: list[dict] = []
    for row_source, servers in sorted(
        source_latest.items(), key=lambda item: (item[0] is not None, item[0] or "")
    ):
        source_stale = sum(
            1
            for observed in servers.values()
            if max(0.0, (now - observed).total_seconds() / 86400) > days
        )
        per_source.append(
            {
                "source": row_source,
                "servers": len(servers),
                "stale_servers": source_stale,
                "stale_rate": source_stale / len(servers) if servers else 0.0,
            }
        )

    return {
        "days": days,
        "window_start": window_start,
        "servers_observed": servers_observed,
        "servers_stale": stale_servers,
        "stale_rate": stale_rate,
        "buckets": [
            {
                "bucket": bucket,
                "servers": count,
                "pct": count / servers_observed if servers_observed else 0.0,
            }
            for bucket, count in bucket_counts.items()
        ],
        "per_source": per_source,
    }


@router.get("/observation-age", response_model=ObservationAgeResponse)
def get_observation_age(
    days: int = Query(default=30, ge=0),
    source: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> ObservationAgeResponse:
    if observation_age_report is not None:
        report = observation_age_report(db, days=days, source=source)
    else:
        report = _build_observation_age_report(db, days=days, source=source)
    return ObservationAgeResponse.model_validate(report)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_db = TestSession()
    now = datetime.now(timezone.utc)
    for index, age in enumerate((0, 3, 20, 90), start=1):
        test_db.add(
            McpToolListSnapshot(
                id=index,
                server_id=f"server-{index}",
                read_date=now - timedelta(days=age),
                tool_name="example_tool",
                source="test",
                observed_at=now - timedelta(days=age),
            )
        )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/tools/observation-age", params={"days": 30})
        assert response.status_code == 200
        payload = response.json()
        assert payload["servers_observed"] == 4
        assert next(
            bucket["servers"]
            for bucket in payload["buckets"]
            if bucket["bucket"] == "30d+"
        ) == 1
        assert abs(payload["stale_rate"] - 0.25) <= 1e-3
        assert all(
            bucket["bucket"] in {"0-1d", "1-7d", "7-30d", "30d+"}
            for bucket in payload["buckets"]
        )

    test_db.close()
    test_engine.dispose()
    print("PASS")