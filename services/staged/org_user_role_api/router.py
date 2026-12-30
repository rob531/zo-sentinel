"""HTTP surface for the org user role API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import Base, get_session

try:
    from .logic import get_org_user_role_summary as _get_org_user_role_summary
except ImportError:
    try:
        from .logic import get_org_users as _get_org_user_role_summary
    except ImportError:
        try:
            from .logic import org_user_role_summary as _get_org_user_role_summary
        except ImportError:
            from .logic import get_org_user_roles as _get_org_user_role_summary

router = APIRouter(prefix="/api", tags=["org-user-role"])


class RoleSummary(BaseModel):
    role: str
    count: int
    oldest_created_at: datetime | str
    newest_created_at: datetime | str


class OrgUser(BaseModel):
    id: str
    email: str
    role: str
    created_at: datetime | str


class OrgUserRoleResponse(BaseModel):
    org_id: str
    org_name: str
    total_users: int
    by_role: list[RoleSummary]
    users: list[OrgUser]


@router.get("/orgs/{org_id}/users", response_model=OrgUserRoleResponse)
def get_org_users(
    org_id: str, db: Session = Depends(get_session)
) -> OrgUserRoleResponse:
    result = _get_org_user_role_summary(db, org_id)
    return OrgUserRoleResponse.model_validate(result)


if __name__ == "__main__":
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
    Base.metadata.create_all(
        engine, tables=[Org.__table__, User.__table__]
    )
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add(Org(id="org-1", name="Seeded Organization"))
        db.add(Org(id="org-2", name="Other Organization"))
        db.add(
            User(
                id="user-1",
                email="admin@example.com",
                org_id="org-1",
                password_hash="test",
                role="admin",
            )
        )
        db.add(
            User(
                id="user-2",
                email="member@example.com",
                org_id="org-1",
                password_hash="test",
                role="member",
            )
        )
        db.add(
            User(
                id="user-3",
                email="other@example.com",
                org_id="org-2",
                password_hash="test",
                role="admin",
            )
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/orgs/org-1/users")
    response.raise_for_status()
    payload: dict[str, Any] = response.json()
    assert payload["total_users"] == 2
    assert any(
        item["role"] == "member" and item["count"] == 1
        for item in payload["by_role"]
    )
    assert len(payload["users"]) == 2
    print("PASS")