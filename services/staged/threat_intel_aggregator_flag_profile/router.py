"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import aggregator_profile
except ImportError:
    try:
        from .logic import get_aggregator_profile as aggregator_profile
    except ImportError:
        from .logic import aggregator_flag_profile as aggregator_profile


router = APIRouter(prefix="/api/threat-intel", tags=["threat-intel"])


class IndicatorTypeProfile(BaseModel):
    indicator_type: str
    rows: int
    aggregator_rows: int
    distinct_pulses: int
    newest_fetched_at: Optional[datetime] = None
    oldest_fetched_at: Optional[datetime] = None


class AggregatorProfileResponse(BaseModel):
    total_indicators: int
    aggregator_row_count: int
    aggregator_pulse_count: int
    by_indicator_type: list[IndicatorTypeProfile]


@router.get(
    "/aggregator-profile",
    response_model=AggregatorProfileResponse,
)
def get_aggregator_profile_route(
    db: Session = Depends(get_session),
) -> AggregatorProfileResponse:
    profile = aggregator_profile(db)
    return AggregatorProfileResponse(**profile)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ThreatIntelRef

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_db = TestingSession()

    test_db.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Alpha",
                is_aggregator=True,
                source="alpha",
                source_url="https://alpha.example/1",
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="alpha.example",
                pulse_id="pulse-2",
                pulse_name="Beta",
                is_aggregator=True,
                source="beta",
                source_url="https://beta.example/2",
            ),
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.2",
                pulse_id="pulse-3",
                pulse_name="Gamma",
                is_aggregator=False,
                source="gamma",
                source_url="https://gamma.example/3",
            ),
            ThreatIntelRef(
                indicator_type="hash",
                indicator_value="a" * 64,
                pulse_id="pulse-4",
                pulse_name="Delta",
                is_aggregator=False,
                source="delta",
                source_url="https://delta.example/4",
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        yield test_db

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/threat-intel/aggregator-profile")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_indicators"] == 4, payload
        assert payload["aggregator_row_count"] == 2, payload
        assert len(payload["by_indicator_type"]) == 3, payload

    test_db.close()
    test_engine.dispose()
    print("PASS")