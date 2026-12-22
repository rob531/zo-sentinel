"""HTTP surface for the threat intelligence pulse-size histogram service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import pulse_size_histogram

router = APIRouter(
    prefix="/api/threat-intel",
    tags=["threat-intel"],
)


class PulseSizeBucket(BaseModel):
    bucket: str
    pulse_count: int
    ref_count: int


class TopPulse(BaseModel):
    pulse_id: int
    pulse_name: str | None = None
    ref_count: int
    is_aggregator: bool
    pulse_created: datetime | None = None


class PulseSizeHistogramResponse(BaseModel):
    total_refs: int
    distinct_pulses: int
    buckets: list[PulseSizeBucket]
    top_pulses: list[TopPulse]


@router.get(
    "/pulse-size-histogram",
    response_model=PulseSizeHistogramResponse,
)
def get_pulse_size_histogram(
    db: Session = Depends(get_session),
) -> PulseSizeHistogramResponse:
    result = pulse_size_histogram(db)
    return PulseSizeHistogramResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        for pulse_id, pulse_name, ref_count in (
            (1001, "one-reference", 1),
            (1002, "three-references", 3),
            (1003, "twenty-five-references", 25),
        ):
            for index in range(ref_count):
                session.add(
                    ThreatIntelRef(
                        indicator_type="ip",
                        indicator_value=f"192.0.2.{pulse_id % 256}:{index}",
                        pulse_id=pulse_id,
                        pulse_name=pulse_name,
                        is_aggregator=False,
                        source="self-test",
                        source_url=f"https://example.test/pulses/{pulse_id}/{index}",
                    )
                )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/threat-intel/pulse-size-histogram"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["distinct_pulses"] == 3, payload
    assert payload["total_refs"] == 29, payload
    assert payload["top_pulses"][0]["ref_count"] == 25, payload
    assert sum(bucket["pulse_count"] for bucket in payload["buckets"]) == 3, payload

    print("PASS")