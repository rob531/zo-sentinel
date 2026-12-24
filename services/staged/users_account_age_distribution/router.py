"""HTTP surface for the users account-age distribution service."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User

from .logic import account_age_distribution

router = APIRouter(prefix="/api", tags=["users"])


class AgeBandResponse(BaseModel):
    band: str
    count: int
    pct: float


class RoleAgeResponse(BaseModel):
    count: int
    median_days_old: Optional[float]


class AccountAgeDistributionResponse(BaseModel):
    total: int
    bands: list[AgeBandResponse]
    by_role: dict[str, RoleAgeResponse]
    clerk_synced_vs_local: dict[str, int]
    generated_at: datetime


@router.get(
    "/users/account-age",
    response_model=AccountAgeDistributionResponse,
)
def get_account_age_distribution(
    db: Session = Depends(get_session),
) -> AccountAgeDistributionResponse:
    return AccountAgeDistributionResponse(**account_age_distribution(db))


if __name__ == "__main__":
    from datetime import timedelta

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
    User.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now()
    rows = [
        User(
            id=1,
            email="one@example.com",
            org_id="org-test",
            password_hash="test",
            role="admin",
            created_at=now - timedelta(days=2),
            clerk_id=None,
            clerk_synced_via="clerk",
            clerk_created_at=None,
        ),
        User(
            id=2,
            email="two@example.com",
            org_id="org-test",
            password_hash="test",
            role="member",
            created_at=now - timedelta(days=45),
            clerk_id=None,
            clerk_synced_via="local",
            clerk_created_at=None,
        ),
        User(
            id=3,
            email="three@example.com",
            org_id="org-test",
            password_hash="test",
            role="member",
            created_at=now - timedelta(days=200),
            clerk_id=None,
            clerk_synced_via="local",
            clerk_created_at=None,
        ),
    ]

    with TestSession() as session:
        session.add_all(rows)
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/users/account-age")
    response.raise_for_status()
    payload = response.json()
    assert response.status_code == 200
    assert sum(band["count"] for band in payload["bands"]) == len(rows)
    assert "admin" in payload["by_role"]
    assert "member" in payload["by_role"]
    assert "clerk_synced_vs_local" in payload
    print("PASS")