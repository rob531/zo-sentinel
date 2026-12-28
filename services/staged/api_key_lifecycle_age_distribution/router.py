"""HTTP surface for API key lifecycle age distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import api_key_lifecycle_age_distribution as _lifecycle_age_distribution
except ImportError:
    try:
        from .logic import get_api_key_lifecycle_age_distribution as _lifecycle_age_distribution
    except ImportError:
        try:
            from .logic import lifecycle_age_distribution as _lifecycle_age_distribution
        except ImportError:
            from .logic import get_lifecycle_age_distribution as _lifecycle_age_distribution

router = APIRouter(prefix="/api", tags=["api-keys"])


class BucketResponse(BaseModel):
    bucket: str
    count: int


class OrganizationLifecycleResponse(BaseModel):
    org_id: str
    total: int
    buckets: list[BucketResponse]


class LifecycleAgeDistributionResponse(BaseModel):
    months: int
    orgs: list[OrganizationLifecycleResponse]
    grand_total: int


@router.get(
    "/api-keys/lifecycle",
    response_model=LifecycleAgeDistributionResponse,
)
def get_api_key_lifecycle(
    months: int = Query(..., ge=1),
    since: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> LifecycleAgeDistributionResponse:
    result = _lifecycle_age_distribution(db, months=months, since=since)
    return LifecycleAgeDistributionResponse(
        months=months,
        orgs=result["orgs"],
        grand_total=result["grand_total"],
    )


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ApiKey, Org

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    from app.db import Base

    Base.metadata.create_all(test_engine)

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with TestingSession() as session:
        session.add(Org(id="org-a", name="Organization A"))
        session.add(Org(id="org-b", name="Organization B"))
        session.add_all(
            [
                ApiKey(
                    id="key-a-1",
                    org_id="org-a",
                    key_hash="hash-a-1",
                    label="key-a-1",
                    created_at=now - timedelta(days=10),
                ),
                ApiKey(
                    id="key-a-2",
                    org_id="org-a",
                    key_hash="hash-a-2",
                    label="key-a-2",
                    created_at=now - timedelta(days=15),
                ),
                ApiKey(
                    id="key-b-1",
                    org_id="org-b",
                    key_hash="hash-b-1",
                    label="key-b-1",
                    created_at=now - timedelta(days=45),
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/api-keys/lifecycle", params={"months": 12})
        assert response.status_code == 200
        payload = response.json()
        assert payload["grand_total"] == 3
        org_a = next(org for org in payload["orgs"] if org["org_id"] == "org-a")
        assert org_a["total"] == 2
        assert any(
            bucket["bucket"] == "0-1mo" and bucket["count"] == 2
            for bucket in org_a["buckets"]
        )

    print("PASS")