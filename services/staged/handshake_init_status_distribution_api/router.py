"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import distribution_init_status

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class InitStatusBucket(BaseModel):
    init_status: int
    count: int
    share: float


class InitStatusDistributionResponse(BaseModel):
    total: int
    buckets: list[InitStatusBucket]


@router.get(
    "/init-status-distribution",
    response_model=InitStatusDistributionResponse,
)
def get_init_status_distribution(
    db: Session = Depends(get_session),
    source: str | None = Query(default=None),
) -> InitStatusDistributionResponse:
    result = distribution_init_status(db, source=source)

    if isinstance(result, dict) and "buckets" in result:
        raw_buckets = result.get("buckets") or []
        total = result.get("total")
    else:
        raw_buckets = []
        total = None
        if isinstance(result, dict):
            for init_status, count in result.items():
                raw_buckets.append({"init_status": init_status, "count": count})

    buckets: list[InitStatusBucket] = []
    for bucket in raw_buckets:
        if isinstance(bucket, dict):
            init_status = int(bucket["init_status"])
            count = int(bucket["count"])
            share = bucket.get("share")
        else:
            init_status = int(bucket.init_status)
            count = int(bucket.count)
            share = getattr(bucket, "share", None)

        buckets.append(
            InitStatusBucket(
                init_status=init_status,
                count=count,
                share=float(share) if share is not None else 0.0,
            )
        )

    buckets.sort(key=lambda bucket: bucket.init_status)

    computed_total = sum(bucket.count for bucket in buckets)
    if total is None:
        total = computed_total
    total = int(total)

    if not any(bucket.share for bucket in buckets) and total:
        buckets = [
            InitStatusBucket(
                init_status=bucket.init_status,
                count=bucket.count,
                share=bucket.count / total,
            )
            for bucket in buckets
        ]

    return InitStatusDistributionResponse(total=total, buckets=buckets)


if __name__ == "__main__":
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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        for server_id, init_status in (
            ("self-test-0", 0),
            ("self-test-1", 0),
            ("self-test-2", 1),
        ):
            test_db.add(
                McpHandshakeReading(
                    read_date="2024-01-01",
                    server_id=server_id,
                    init_status=init_status,
                    source="self-test",
                )
            )
        test_db.commit()

    def override_get_session():
        with TestSession() as test_db:
            yield test_db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/handshake/init-status-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["buckets"][0]["init_status"] == 0
    assert payload["buckets"][0]["count"] == 2
    assert [bucket["init_status"] for bucket in payload["buckets"]] == sorted(
        bucket["init_status"] for bucket in payload["buckets"]
    )
    print("PASS")