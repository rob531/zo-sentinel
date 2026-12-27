"""HTTP surface for org tenancy growth."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User

from .logic import org_growth

router = APIRouter(prefix="/api", tags=["orgs"])


class OrgGrowthPoint(BaseModel):
    date: date
    orgs_created: int


class OrgSize(BaseModel):
    org_id: int
    name: str
    users: int


class OrgGrowthResponse(BaseModel):
    days: int
    total_orgs: int
    series: list[OrgGrowthPoint]
    org_sizes: list[OrgSize]


@router.get("/orgs/growth", response_model=OrgGrowthResponse)
def get_org_growth(
    days: int | None = Query(default=90, ge=1, le=365),
    db: Session = Depends(get_session),
) -> OrgGrowthResponse:
    effective_days = 90 if days is None else max(1, min(days, 365))
    payload: dict[str, Any] = org_growth(db, effective_days)
    return OrgGrowthResponse(**payload)


def _self_test() -> None:
    from datetime import datetime, timedelta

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
    Org.metadata.create_all(engine)
    User.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    with TestingSession.begin() as session:
        session.add_all(
            [
                Org(id=101, name="Acme", created_at=now - timedelta(days=1)),
                Org(id=102, name="Beta", created_at=now - timedelta(days=1)),
                Org(id=103, name="Gamma", created_at=now),
            ]
        )
        session.add_all(
            [
                User(
                    id=201,
                    email="one@example.com",
                    org_id=101,
                    role="member",
                    password_hash="test",
                    created_at=now,
                ),
                User(
                    id=202,
                    email="two@example.com",
                    org_id=101,
                    role="member",
                    password_hash="test",
                    created_at=now,
                ),
                User(
                    id=203,
                    email="three@example.com",
                    org_id=102,
                    role="member",
                    password_hash="test",
                    created_at=now,
                ),
                User(
                    id=204,
                    email="four@example.com",
                    org_id=102,
                    role="member",
                    password_hash="test",
                    created_at=now,
                ),
                User(
                    id=205,
                    email="five@example.com",
                    org_id=103,
                    role="member",
                    password_hash="test",
                    created_at=now,
                ),
            ]
        )

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/orgs/growth?days=2")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_orgs"] == 3
        assert len(payload["series"]) == 2
        assert sum(point["orgs_created"] for point in payload["series"]) == 3
        assert any(
            org["org_id"] == 101 and org["users"] == 2
            for org in payload["org_sizes"]
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()