"""HTTP surface for the user account age distribution service."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import account_age_distribution

router = APIRouter(prefix="/api/users", tags=["user_account_age_distribution"])

_ROLE_NAMES = ("admin", "analyst", "viewer")


class AccountAgeBucket(BaseModel):
    bucket: str
    count: int
    by_role: dict[str, int]


class AccountAgeDistributionResponse(BaseModel):
    months: int
    buckets: list[AccountAgeBucket]
    total: int


def _normalise_result(result: Any, months: int) -> AccountAgeDistributionResponse:
    if isinstance(result, Mapping):
        raw_buckets = result.get("buckets", [])
    else:
        raw_buckets = result

    buckets: list[AccountAgeBucket] = []
    for item in raw_buckets or []:
        if isinstance(item, Mapping):
            label = str(item.get("bucket", ""))
            count = int(item.get("count", 0))
            raw_roles = item.get("by_role", {}) or {}
        else:
            label = str(getattr(item, "bucket", ""))
            count = int(getattr(item, "count", 0))
            raw_roles = getattr(item, "by_role", {}) or {}

        by_role = {
            role: int(raw_roles.get(role, 0))
            for role in _ROLE_NAMES
        }
        for role, value in raw_roles.items():
            if role not in by_role:
                by_role[str(role)] = int(value)

        buckets.append(AccountAgeBucket(bucket=label, count=count, by_role=by_role))

    return AccountAgeDistributionResponse(
        months=months,
        buckets=buckets,
        total=sum(bucket.count for bucket in buckets),
    )


@router.get(
    "/account-age",
    response_model=AccountAgeDistributionResponse,
)
def get_account_age_distribution(
    months: int = Query(default=12, ge=1, le=120),
    db: Session = Depends(get_session),
) -> AccountAgeDistributionResponse:
    result = account_age_distribution(db, months)
    return _normalise_result(result, months)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org, User

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestingSessionLocal() as session:
        session.add(Org(id="org-age-test", name="Age Test Org"))
        session.add_all(
            [
                User(
                    id="user-age-1",
                    email="age1@example.com",
                    org_id="org-age-test",
                    password_hash="test",
                    role="admin",
                    created_at=now - timedelta(days=10),
                ),
                User(
                    id="user-age-2",
                    email="age2@example.com",
                    org_id="org-age-test",
                    password_hash="test",
                    role="analyst",
                    created_at=now - timedelta(days=90),
                ),
                User(
                    id="user-age-3",
                    email="age3@example.com",
                    org_id="org-age-test",
                    password_hash="test",
                    role="analyst",
                    created_at=now - timedelta(days=400),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/users/account-age", params={"months": 24})
    assert response.status_code == 200
    payload = response.json()
    labels = {bucket["bucket"] for bucket in payload["buckets"]}
    assert "0-1mo" in labels
    assert "12-24mo" in labels
    assert payload["total"] == 3
    assert next(
        bucket for bucket in payload["buckets"] if bucket["bucket"] == "0-1mo"
    )["count"] == 1
    print("PASS")