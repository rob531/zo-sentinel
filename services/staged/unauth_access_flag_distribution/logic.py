"""Logic and FastAPI routes for unauthenticated-access flag distribution."""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


class FlagBucket(BaseModel):
    unauth_access: str
    servers: int
    rows: int


class SourceBucket(BaseModel):
    source: str
    servers: int


class FlagDistribution(BaseModel):
    total_servers: int
    buckets: List[FlagBucket]
    by_source: List[SourceBucket]


router = APIRouter(prefix="/api")
app = FastAPI()
app.include_router(router)


def _normalised(value):
    return func.coalesce(func.nullif(func.trim(value), ""), "UNKNOWN")


def flag_distribution(db: Session) -> FlagDistribution:
    """Return server counts grouped by unauthenticated-access flag and source."""
    normalised_flag = _normalised(McpUnauthAccess.unauth_access)
    normalised_source = _normalised(McpUnauthAccess.source)

    total_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
        ).scalar_one()
    )

    flag_rows = db.execute(
        select(
            normalised_flag.label("unauth_access"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label("servers"),
            func.count().label("rows"),
        )
        .group_by(normalised_flag)
    ).all()

    source_rows = db.execute(
        select(
            normalised_source.label("source"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label("servers"),
        )
        .group_by(normalised_source)
    ).all()

    buckets = [
        FlagBucket(
            unauth_access=str(row.unauth_access),
            servers=int(row.servers),
            rows=int(row.rows),
        )
        for row in flag_rows
    ]
    buckets.sort(key=lambda bucket: (-bucket.servers, bucket.unauth_access))

    by_source = [
        SourceBucket(source=str(row.source), servers=int(row.servers))
        for row in source_rows
    ]
    by_source.sort(key=lambda bucket: (-bucket.servers, bucket.source))

    return FlagDistribution(
        total_servers=total_servers,
        buckets=buckets,
        by_source=by_source,
    )


@router.get(
    "/unauth/flag-distribution",
    response_model=FlagDistribution,
)
def get_flag_distribution(db: Session = Depends(get_session)) -> FlagDistribution:
    return flag_distribution(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)

    with Session(engine) as db:
        db.add_all(
            [
                McpUnauthAccess(server_id="server-1", unauth_access="true", source="alpha"),
                McpUnauthAccess(server_id="server-2", unauth_access="true", source="alpha"),
                McpUnauthAccess(server_id="server-3", unauth_access="true", source="beta"),
                McpUnauthAccess(server_id="server-4", unauth_access="false", source="gamma"),
                McpUnauthAccess(server_id="server-5", unauth_access=None, source="gamma"),
            ]
        )
        db.commit()

        test_app.dependency_overrides[get_session] = lambda: db
        response = TestClient(test_app).get("/api/unauth/flag-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 5
        true_bucket = next(
            bucket for bucket in payload["buckets"] if bucket["unauth_access"] == "true"
        )
        assert true_bucket["servers"] == 3
        assert any(bucket["unauth_access"] == "UNKNOWN" for bucket in payload["buckets"])
        assert {bucket["source"] for bucket in payload["by_source"]} == {
            "alpha",
            "beta",
            "gamma",
        }
        print("PASS")