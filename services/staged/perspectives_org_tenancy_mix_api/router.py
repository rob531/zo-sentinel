"""HTTP surface for the perspectives organization tenancy mix service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective

from .logic import org_tenancy_mix

router = APIRouter(prefix="/api", tags=["perspectives"])


class OrgTenancyBucket(BaseModel):
    org_id: str
    count: int


class OrgTenancyMixResponse(BaseModel):
    total: int
    orgs: int
    buckets: list[OrgTenancyBucket]


@router.get(
    "/perspectives/org-tenancy-mix",
    response_model=OrgTenancyMixResponse,
)
def get_org_tenancy_mix(
    db: Session = Depends(get_session),
) -> OrgTenancyMixResponse:
    return OrgTenancyMixResponse(**org_tenancy_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                Perspective(
                    id="perspective-1",
                    name="Perspective 1",
                    description="First perspective",
                    facet_filters={},
                    created_by="user-1",
                    org_id="org_a",
                ),
                Perspective(
                    id="perspective-2",
                    name="Perspective 2",
                    description="Second perspective",
                    facet_filters={},
                    created_by="user-1",
                    org_id="org_a",
                ),
                Perspective(
                    id="perspective-3",
                    name="Perspective 3",
                    description="Third perspective",
                    facet_filters={},
                    created_by="user-2",
                    org_id="org_b",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/perspectives/org-tenancy-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["orgs"] == 2
    assert any(
        bucket["org_id"] == "org_a" and bucket["count"] == 2
        for bucket in payload["buckets"]
    )
    print("PASS")