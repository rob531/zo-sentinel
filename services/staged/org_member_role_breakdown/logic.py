"""Logic for organization member counts grouped by role."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User


def get_org_member_role_breakdown(db: Session) -> Dict[str, Any]:
    """Return member counts by role for every organization."""
    user_rows = db.execute(
        select(User.id, User.org_id, User.role, User.created_at).order_by(
            User.created_at, User.id
        )
    ).all()
    org_rows = db.execute(
        select(Org.id, Org.name, Org.created_at).order_by(Org.created_at, Org.id)
    ).all()

    roles_by_org: Dict[Any, Dict[str, int]] = {}
    role_totals: Dict[str, int] = {}

    for _, org_id, role, _ in user_rows:
        role_name = role or "unknown"
        role_totals[role_name] = role_totals.get(role_name, 0) + 1
        org_roles = roles_by_org.setdefault(org_id, {})
        org_roles[role_name] = org_roles.get(role_name, 0) + 1

    orgs = []
    orgs_without_members = 0
    for org_id, org_name, _ in org_rows:
        org_roles = roles_by_org.get(org_id, {})
        total_members = sum(org_roles.values())
        if total_members == 0:
            orgs_without_members += 1
        orgs.append(
            {
                "org_id": org_id,
                "org_name": org_name,
                "total_members": total_members,
                "roles": org_roles,
            }
        )

    return {
        "orgs": orgs,
        "role_totals": role_totals,
        "orgs_without_members": orgs_without_members,
    }


org_member_role_breakdown = get_org_member_role_breakdown
compute_org_member_role_breakdown = get_org_member_role_breakdown
build_org_member_role_breakdown = get_org_member_role_breakdown


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    testing_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(testing_engine)
    User.__table__.create(testing_engine)
    TestingSession = sessionmaker(bind=testing_engine, expire_on_commit=False)

    with TestingSession() as db:
        db.add_all(
            [
                Org(id="org-one", name="Organization One"),
                Org(id="org-empty", name="Empty Organization"),
                User(
                    id="user-one",
                    org_id="org-one",
                    email="one@example.com",
                    password_hash="test",
                    role="admin",
                ),
                User(
                    id="user-two",
                    org_id="org-one",
                    email="two@example.com",
                    password_hash="test",
                    role="admin",
                ),
                User(
                    id="user-three",
                    org_id="org-one",
                    email="three@example.com",
                    password_hash="test",
                    role="analyst",
                ),
            ]
        )
        db.commit()

    testing_app = FastAPI()

    @testing_app.get("/api/orgs/members/roles")
    def member_roles(db: Session = Depends(get_session)):
        return get_org_member_role_breakdown(db)

    testing_app.dependency_overrides[get_session] = lambda: TestingSession()
    try:
        with TestClient(testing_app) as client:
            response = client.get("/api/orgs/members/roles")
            assert response.status_code == 200
            payload = response.json()
            assert len(payload["orgs"]) == 2
            empty_org = next(
                org for org in payload["orgs"] if org["org_id"] == "org-empty"
            )
            assert empty_org["total_members"] == 0
            assert empty_org["roles"] == {}
            assert payload["role_totals"]["admin"] == 2
            assert payload["role_totals"]["analyst"] == 1
            assert payload["orgs_without_members"] == 1
    finally:
        testing_app.dependency_overrides.clear()
        testing_engine.dispose()

    print("PASS")