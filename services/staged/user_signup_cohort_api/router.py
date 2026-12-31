"""HTTP surface for the user signup cohort service."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User

from .logic import get_signup_cohort

router = APIRouter(prefix="/api", tags=["users"])


class SignupCohortMonth(BaseModel):
    month: str
    created: int
    local_only: int


class SignupCohortResponse(BaseModel):
    months: int
    series: list[SignupCohortMonth]
    total_created: int
    total_local_only: int


@router.get("/users/signup-cohort", response_model=SignupCohortResponse)
def signup_cohort(
    months: int = Query(12, ge=1, le=120),
    db: Session = Depends(get_session),
) -> SignupCohortResponse:
    result: dict[str, Any] = get_signup_cohort(db, months)
    return SignupCohortResponse(**result)


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine)

    now = datetime.utcnow()
    current_month = now.replace(day=15, hour=12, minute=0, second=0, microsecond=0)
    previous_month = (current_month.replace(day=1) - timedelta(days=1)).replace(
        day=15, hour=12, minute=0, second=0, microsecond=0
    )

    with TestSession() as session:
        session.add_all(
            [
                User(
                    id=101,
                    email="one@example.test",
                    org_id=1,
                    password_hash="test",
                    role="member",
                    created_at=current_month,
                    clerk_id="clerk_one",
                ),
                User(
                    id=102,
                    email="two@example.test",
                    org_id=1,
                    password_hash="test",
                    role="member",
                    created_at=current_month,
                    clerk_id=None,
                ),
                User(
                    id=103,
                    email="three@example.test",
                    org_id=1,
                    password_hash="test",
                    role="member",
                    created_at=previous_month,
                    clerk_id="clerk_three",
                ),
                User(
                    id=104,
                    email="four@example.test",
                    org_id=1,
                    password_hash="test",
                    role="member",
                    created_at=previous_month,
                    clerk_id=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/users/signup-cohort?months=2")
    assert response.status_code == 200
    payload = response.json()
    assert payload["months"] == 2
    assert len(payload["series"]) == 2
    assert sum(item["created"] for item in payload["series"]) == 4
    assert payload["total_created"] == 4
    assert payload["total_local_only"] == 2
    assert sum(item["local_only"] for item in payload["series"]) == 2
    print("PASS")