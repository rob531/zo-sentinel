"""HTTP surface for API key creation-age distribution reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_creation_age_distribution

router = APIRouter(prefix="/api", tags=["api-key-creation-age-distribution"])


class AgeBand(BaseModel):
    band: str
    count: int


class AgeDistributionResponse(BaseModel):
    total: int
    bands: list[AgeBand]
    oldest_created_at: str | None = None
    newest_created_at: str | None = None
    unlabeled: int


@router.get("/keys/age-distribution", response_model=AgeDistributionResponse)
def get_age_distribution(
    db: Session = Depends(get_session),
) -> AgeDistributionResponse:
    result = api_key_creation_age_distribution(db)
    return AgeDistributionResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ApiKey

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ApiKey.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with testing_session() as session:
        for days, label in (
            (1, "recent"),
            (15, "month"),
            (60, "quarter"),
            (400, "old"),
        ):
            session.add(
                ApiKey(
                    id=str(uuid4()),
                    org_id=str(uuid4()),
                    key_hash=f"secret-{uuid4()}",
                    label=label,
                    created_at=now - timedelta(days=days),
                )
            )
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/keys/age-distribution")
    response.raise_for_status()
    payload = response.json()

    assert "bands" in payload
    assert sum(band["count"] for band in payload["bands"]) == payload["total"]
    assert "key_hash" not in payload
    assert all("key_hash" not in band for band in payload["bands"])

    print("PASS")