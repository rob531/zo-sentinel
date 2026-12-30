"""Data and API layer for organisation role headcounts."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


router = APIRouter()


class RoleHeadcountEntry(BaseModel):
    org_id: str
    role: str
    headcount: int
    first_joined_at: Optional[str] = None
    latest_joined_at: Optional[str] = None


class RoleHeadcountResponse(BaseModel):
    orgs: List[RoleHeadcountEntry]
    total_orgs: int
    roles: List[str]


def _isoformat(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def role_headcount(db: Session, org_id: Optional[str] = None) -> Dict[str, object]:
    """Return role headcounts grouped by organisation from the real users table."""
    statement = (
        select(
            User.org_id,
            User.role,
            func.count().label("headcount"),
            func.min(User.created_at).label("first_joined_at"),
            func.max(User.created_at).label("latest_joined_at"),
        )
        .group_by(User.org_id, User.role)
        .order_by(User.org_id, User.role)
    )
    if org_id is not None:
        statement = statement.where(User.org_id == org_id)

    rows = db.execute(statement).all()
    orgs: List[Dict[str, object]] = []
    roles = set()
    organisation_ids = set()

    for row_org_id, row_role, count, first_joined_at, latest_joined_at in rows:
        reported_org_id = row_org_id if row_org_id is not None else "unknown"
        reported_role = row_role if row_role is not None else ""
        organisation_ids.add(reported_org_id)
        roles.add(reported_role)
        orgs.append(
            {
                "org_id": reported_org_id,
                "role": reported_role,
                "headcount": int(count),
                "first_joined_at": _isoformat(first_joined_at),
                "latest_joined_at": _isoformat(latest_joined_at),
            }
        )

    return {
        "orgs": orgs,
        "total_orgs": len(organisation_ids),
        "roles": sorted(roles),
    }


get_role_headcount = role_headcount


@router.get(
    "/orgs/role-headcount",
    response_model=RoleHeadcountResponse,
)
def get_org_role_headcount(
    org_id: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Expose role headcounts for one organisation or all organisations."""
    return role_headcount(db, org_id=org_id)


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    db.add(Org(id="org-a", name="Organisation A"))
    db.add(Org(id="org-b", name="Organisation B"))
    db.add_all(
        [
            User(
                id="user-1",
                email="one@example.test",
                org_id="org-a",
                password_hash="hash-1",
                role="admin",
                created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            User(
                id="user-2",
                email="two@example.test",
                org_id="org-a",
                password_hash="hash-2",
                role="admin",
                created_at=datetime(2024, 2, 1, tzinfo=timezone.utc),
            ),
            User(
                id="user-3",
                email="three@example.test",
                org_id="org-a",
                password_hash="hash-3",
                role="member",
                created_at=datetime(2024, 3, 1, tzinfo=timezone.utc),
            ),
            User(
                id="user-4",
                email="four@example.test",
                org_id="org-b",
                password_hash="hash-4",
                role="viewer",
                created_at=datetime(2024, 4, 1, tzinfo=timezone.utc),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router, prefix="/api")

    with TestClient(test_app) as client:
        response = client.get("/api/orgs/role-headcount")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_orgs"] == 2
        counts = {
            (entry["org_id"], entry["role"]): entry["headcount"]
            for entry in payload["orgs"]
        }
        assert counts[("org-a", "admin")] == 2
        assert "one@example.test" not in response.text
        assert "two@example.test" not in response.text
        assert "three@example.test" not in response.text
        assert "four@example.test" not in response.text

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()