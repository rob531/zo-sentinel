"""Tenant roster data and computation layer."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org, User


def _mask_key_hash(value: Any) -> str:
    """Return the permitted, masked representation of an API key hash."""
    return f"{str(value or '')[:6]}..."


def get_tenant_roster(db: Session) -> Dict[str, Any]:
    """Build the tenant roster from the real org, user, and API-key tables."""
    rows = db.execute(
        select(
            Org.id,
            Org.name,
            Org.created_at,
            func.count(User.id.distinct()).label("user_count"),
            func.count(ApiKey.id.distinct()).label("key_count"),
        )
        .outerjoin(User, User.org_id == Org.id)
        .outerjoin(ApiKey, ApiKey.org_id == Org.id)
        .group_by(Org.id, Org.name, Org.created_at)
    ).all()

    users = db.execute(select(User)).scalars().all()
    users_by_org: Dict[Any, List[User]] = {}
    for user in users:
        users_by_org.setdefault(user.org_id, []).append(user)

    tenants = []
    for org_id, org_name, created_at, user_count, key_count in rows:
        org_users = users_by_org.get(org_id, [])
        roles = Counter((user.role or "unknown") for user in org_users)
        synced_via = Counter(
            (user.clerk_synced_via or "unknown") for user in org_users
        )
        tenants.append(
            {
                "org_id": org_id,
                "org_name": org_name or "",
                "created_at": created_at,
                "user_count": int(user_count or 0),
                "key_count": int(key_count or 0),
                "roles": dict(sorted(roles.items())),
                "synced_via": dict(sorted(synced_via.items())),
            }
        )

    tenants.sort(key=lambda tenant: (-tenant["user_count"], tenant["org_name"]))
    return {"count": len(tenants), "tenants": tenants}


def get_tenant_users(db: Session, org_id: Any) -> Dict[str, Any]:
    """Return users and masked API-key metadata for one organization."""
    org = db.execute(
        select(Org).where(Org.id == org_id)
    ).scalar_one_or_none()

    if org is None:
        return {
            "org_id": org_id,
            "org_name": "",
            "users": [],
            "keys": [],
        }

    users = db.execute(
        select(User)
        .where(User.org_id == org_id)
        .order_by(User.created_at, User.id)
    ).scalars().all()
    keys = db.execute(
        select(ApiKey)
        .where(ApiKey.org_id == org_id)
        .order_by(ApiKey.created_at, ApiKey.id)
    ).scalars().all()

    key_count = len(keys)
    return {
        "org_id": org.id,
        "org_name": org.name or "",
        "users": [
            {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "created_at": user.created_at,
                "synced_via": user.clerk_synced_via,
                "key_count": key_count,
            }
            for user in users
        ],
        "keys": [
            {
                "id": key.id,
                "label": key.label,
                "created_at": key.created_at,
                "key_hash": _mask_key_hash(key.key_hash),
            }
            for key in keys
        ],
    }


# Compatibility names for routers using the shorter service-specific forms.
tenant_roster = get_tenant_roster
tenant_users = get_tenant_users
get_roster = get_tenant_roster
get_users_for_tenant = get_tenant_users
build_tenant_roster = get_tenant_roster
build_tenant_users = get_tenant_users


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
    Org.__table__.create(engine)
    User.__table__.create(engine)
    ApiKey.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                Org(id="org-1", name="Acme"),
                Org(id="org-2", name="Beta"),
                User(
                    id="user-1",
                    email="admin@example.com",
                    org_id="org-1",
                    password_hash="hash-1",
                    role="admin",
                ),
                User(
                    id="user-2",
                    email="analyst@example.com",
                    org_id="org-1",
                    password_hash="hash-2",
                    role="analyst",
                ),
                User(
                    id="user-3",
                    email="viewer@example.com",
                    org_id="org-2",
                    password_hash="hash-3",
                    role="viewer",
                ),
                ApiKey(
                    id="key-1",
                    org_id="org-1",
                    key_hash="abcdef123456",
                    label="primary",
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-1",
                    key_hash="uvwxyz7890",
                    label="secondary",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/tenant/roster")
    def roster(session=__import__("fastapi").Depends(get_session)):
        return get_tenant_roster(session)

    @test_app.get("/tenants/{org_id}/users")
    def users(org_id: str, session=__import__("fastapi").Depends(get_session)):
        return get_tenant_users(session, org_id)

    client = TestClient(test_app)
    response = client.get("/tenant/roster")
    assert response.status_code == 200
    assert response.json()["count"] == 2
    assert response.json()["tenants"][0]["user_count"] == 2

    response = client.get("/tenants/org-1/users")
    assert response.status_code == 200
    assert len(response.json()["users"]) == 2
    assert "..." in response.json()["keys"][0]["key_hash"]

    response = client.get("/tenants/unknown/users")
    assert response.status_code == 200
    assert response.json()["users"] == []
    print("PASS")