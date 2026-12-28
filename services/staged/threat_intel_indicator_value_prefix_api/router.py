"""HTTP surface for threat-intel indicator value prefix analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import indicator_value_prefixes

router = APIRouter(
    prefix="/api/threat-intel",
    tags=["threat-intel"],
)


class PrefixCount(BaseModel):
    prefix: str
    count: int


class IndicatorValuePrefixResponse(BaseModel):
    total: int
    prefixes: list[PrefixCount]


@router.get(
    "/indicator-value-prefix",
    response_model=IndicatorValuePrefixResponse,
)
def get_indicator_value_prefixes(
    limit: int = 50,
    indicator_type: str | None = None,
    db: Session = Depends(get_session),
) -> IndicatorValuePrefixResponse:
    result = indicator_value_prefixes(
        db,
        limit=limit,
        indicator_type=indicator_type,
    )
    return IndicatorValuePrefixResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    that_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as db:
        db.add_all(
            [
                ThreatIntelRef(
                    id=1,
                    indicator_type="url",
                    indicator_value="alpha:one",
                    pulse_id=1,
                    source="test",
                    source_url="https://example.test/1",
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="url",
                    indicator_value="alpha:two",
                    pulse_id=1,
                    source="test",
                    source_url="https://example.test/2",
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="url",
                    indicator_value="alpha:three",
                    pulse_id=1,
                    source="test",
                    source_url="https://example.test/3",
                ),
                ThreatIntelRef(
                    id=4,
                    indicator_type="url",
                    indicator_value="beta:one",
                    pulse_id=1,
                    source="test",
                    source_url="https://example.test/4",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/threat-intel/indicator-value-prefix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert len({item["prefix"] for item in payload["prefixes"]}) == 2
        assert payload["prefixes"][0]["count"] == 3

        limited = client.get(
            "/api/threat-intel/indicator-value-prefix",
            params={"limit": 1},
        )
        assert limited.status_code == 200
        assert len(limited.json()["prefixes"]) == 1

    print("PASS")