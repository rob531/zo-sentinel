"""HTTP surface for the assessment lag histogram service."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import assessment_lag_histogram

router = APIRouter(prefix="/api", tags=["assessment_lag_histogram_api"])

BUCKET_LABELS = (
    "0-1h",
    "1-6h",
    "6-24h",
    "1-7d",
    ">7d",
    "never assessed",
)


class AssessmentLagBucket(BaseModel):
    bucket: str
    count: int


class AssessmentLagHistogramResponse(BaseModel):
    buckets: list[AssessmentLagBucket]
    total: int
    sla_24h_breaches: int
    never_assessed: int


@router.get(
    "/freshness/assessment-lag",
    response_model=AssessmentLagHistogramResponse,
)
def get_assessment_lag_histogram(
    db: Session = Depends(get_session),
) -> AssessmentLagHistogramResponse:
    result = assessment_lag_histogram(db)

    if hasattr(result, "model_dump"):
        result = result.model_dump()
    elif hasattr(result, "dict"):
        result = result.dict()

    if not isinstance(result, Mapping):
        raise TypeError("assessment_lag_histogram must return a mapping")

    if "buckets" in result:
        bucket_payload = result["buckets"]
        metadata = result
    else:
        bucket_payload = result
        metadata = {}

    counts = {label: 0 for label in BUCKET_LABELS}
    if isinstance(bucket_payload, Mapping):
        for label in BUCKET_LABELS:
            counts[label] = int(bucket_payload.get(label, 0))
    elif isinstance(bucket_payload, Sequence) and not isinstance(
        bucket_payload, (str, bytes)
    ):
        for item in bucket_payload:
            if isinstance(item, Mapping):
                label = str(item["bucket"])
                counts[label] = counts.get(label, 0) + int(item["count"])
            else:
                label, count = item
                counts[str(label)] = counts.get(str(label), 0) + int(count)

    total = int(metadata.get("total", sum(counts.values())))
    never_assessed = int(
        metadata.get("never_assessed", counts["never assessed"])
    )
    sla_24h_breaches = int(
        metadata.get(
            "sla_24h_breaches",
            counts["1-7d"] + counts[">7d"] + counts["never assessed"],
        )
    )

    return AssessmentLagHistogramResponse(
        buckets=[
            AssessmentLagBucket(bucket=label, count=counts[label])
            for label in BUCKET_LABELS
        ],
        total=total,
        sla_24h_breaches=sla_24h_breaches,
        never_assessed=never_assessed,
    )


if __name__ == "__main__":
    import asyncio
    import json
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.utcnow()
    seeded = [
        McpServerRegistry(
            server_id="lag-1",
            first_seen=now - timedelta(minutes=45),
            last_assessed=now - timedelta(minutes=15),
        ),
        McpServerRegistry(
            server_id="lag-2",
            first_seen=now - timedelta(hours=5),
            last_assessed=now - timedelta(hours=3),
        ),
        McpServerRegistry(
            server_id="lag-3",
            first_seen=now - timedelta(days=3),
            last_assessed=now - timedelta(days=2),
        ),
        McpServerRegistry(
            server_id="lag-4",
            first_seen=now - timedelta(days=20),
            last_assessed=now - timedelta(days=1),
        ),
        McpServerRegistry(
            server_id="lag-5",
            first_seen=now - timedelta(days=2),
            last_assessed=None,
        ),
    ]

    with TestSession() as session:
        session.add_all(seeded)
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    async def request() -> tuple[int, dict[str, Any]]:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/freshness/assessment-lag",
            "raw_path": b"/api/freshness/assessment-lag",
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        status = 0
        body = bytearray()

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        await that_app(scope, receive, send)
        return status, json.loads(body)

    status_code, payload = asyncio.run(request())
    assert status_code == 200
    assert payload["total"] == len(seeded)
    assert sum(item["count"] for item in payload["buckets"]) == len(seeded)
    assert payload["never_assessed"] >= 1
    print("PASS")