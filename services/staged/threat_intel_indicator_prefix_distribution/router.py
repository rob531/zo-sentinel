"""HTTP surface for the threat intelligence indicator prefix distribution service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import indicator_prefix_distribution

router = APIRouter(
    prefix="/api/threat-intel",
    tags=["threat-intel"],
)


class PrefixCount(BaseModel):
    prefix: str
    count: int


class IndicatorPrefixDistributionResponse(BaseModel):
    total_refs: int
    distinct_pulses: int
    prefixes: list[PrefixCount]


@router.get(
    "/indicator-prefixes",
    response_model=IndicatorPrefixDistributionResponse,
)
def get_indicator_prefixes(
    db: Session = Depends(get_session),
) -> IndicatorPrefixDistributionResponse:
    distribution = indicator_prefix_distribution(db)
    return IndicatorPrefixDistributionResponse(
        total_refs=distribution["total_refs"],
        distinct_pulses=distribution["distinct_pulses"],
        prefixes=[
            PrefixCount(prefix=item["prefix"], count=item["count"])
            for item in distribution["prefixes"]
        ],
    )


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    values = [
        "https://a.example",
        "http://b.example",
        "sha256:abc",
        "ip:1.2.3.4",
        "other-value",
    ]
    with session_factory() as session:
        for index, value in enumerate(values, start=1):
            session.add(
                ThreatIntelRef(
                    id=index,
                    indicator_type="indicator",
                    indicator_value=value,
                    pulse_id=f"pulse-{index}",
                    source="self-test",
                    source_url=f"https://example.test/{index}",
                )
            )
        session.commit()

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/threat-intel/indicator-prefixes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_refs"] == 5
    assert payload["distinct_pulses"] == 5

    counts = {item["prefix"]: item["count"] for item in payload["prefixes"]}
    assert counts["https://"] == 1
    assert counts["http://"] == 1
    assert counts["sha256:"] == 1
    assert counts["ip:"] == 1
    assert counts["other"] == 1


if __name__ == "__main__":
    _self_test()
    print("PASS")