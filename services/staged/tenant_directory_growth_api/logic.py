"""Tenant directory growth computation over the real application models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org, User


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _email_domain(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None
    domain = email.rsplit("@", 1)[1].strip().lower()
    return domain or None


def _role_bucket(role: Optional[str]) -> str:
    normalized = (role or "").strip().lower()
    if normalized in {"admin", "analyst", "viewer"}:
        return normalized
    return "other"


def tenant_directory(db: Session) -> Dict[str, object]:
    """Build the tenant directory growth view without exposing user identity data."""
    org_rows = db.execute(select(Org.id, Org.name, Org.created_at)).all()
    user_rows = db.execute(select(User.org_id, User.role, User.email)).all()
    key_rows = db.execute(select(ApiKey.org_id, ApiKey.created_at)).all()

    users_by_org: Dict[str, list[tuple[Optional[str], Optional[str]]]] = {}
    for org_id, role, email in user_rows:
        users_by_org.setdefault(org_id, []).append((role, email))

    keys_by_org: Dict[str, list[datetime]] = {}
    for org_id, created_at in key_rows:
        keys_by_org.setdefault(org_id, []).append(created_at)

    now = datetime.now(timezone.utc)
    orgs = []

    for org_id, name, created_at in sorted(org_rows, key=lambda row: str(row[0])):
        org_users = users_by_org.get(org_id, [])
        role_counts = {"admin": 0, "analyst": 0, "viewer": 0, "other": 0}
        email_domains = set()

        for role, email in org_users:
            role_counts[_role_bucket(role)] += 1
            domain = _email_domain(email)
            if domain is not None:
                email_domains.add(domain)

        org_created_at = _as_utc(created_at)
        age_days = (
            max(0.0, (now - org_created_at).total_seconds() / 86400.0)
            if org_created_at is not None
            else 0.0
        )

        key_times = [
            timestamp
            for timestamp in (_as_utc(value) for value in keys_by_org.get(org_id, []))
            if timestamp is not None
        ]
        last_key = max(key_times) if key_times else None

        orgs.append(
            {
                "org_id": str(org_id),
                "name": name,
                "users": len(org_users),
                "roles": role_counts,
                "api_keys": len(keys_by_org.get(org_id, [])),
                "email_domains": len(email_domains),
                "age_days": float(age_days),
                "last_key_issued_at": last_key.isoformat() if last_key else None,
            }
        )

    return {
        "orgs": orgs,
        "totals": {
            "orgs": len(orgs),
            "users": sum(int(org["users"]) for org in orgs),
            "api_keys": sum(int(org["api_keys"]) for org in orgs),
        },
    }


def get_tenant_directory(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use a getter-style helper."""
    return tenant_directory(db)


def build_tenant_directory(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use a builder-style helper."""
    return tenant_directory(db)


def compute_tenant_directory(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use a computation-style helper."""
    return tenant_directory(db)


def directory_growth(db: Session) -> Dict[str, object]:
    """Compatibility name for the tenant directory growth computation."""
    return tenant_directory(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()

    @test_app.get("/api/tenants/directory")
    def _directory(session: Session = Depends(get_session)):
        return tenant_directory(session)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    ApiKey.__table__.create(engine)

    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    test_app.dependency_overrides[get_session] = lambda: db

    try:
        db.add_all(
            [
                Org(id="org-1", name="First Organization", created_at=datetime(2024, 1, 1)),
                Org(id="org-2", name="Second Organization", created_at=datetime(2024, 1, 2)),
                User(
                    id="user-1",
                    org_id="org-1",
                    role="admin",
                    email="admin@example.com",
                    password_hash="private-password-1",
                    created_at=datetime(2024, 1, 3),
                ),
                User(
                    id="user-2",
                    org_id="org-1",
                    role="unknown-role",
                    email="other@example.com",
                    password_hash="private-password-2",
                    created_at=datetime(2024, 1, 4),
                ),
                User(
                    id="user-3",
                    org_id="org-2",
                    role="viewer",
                    email="viewer@second.example",
                    password_hash="private-password-3",
                    created_at=datetime(2024, 1, 5),
                ),
                ApiKey(
                    id="key-1",
                    org_id="org-1",
                    key_hash="private-key-1",
                    label="primary",
                    created_at=datetime(2024, 2, 1),
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-1",
                    key_hash="private-key-2",
                    label="secondary",
                    created_at=datetime(2024, 2, 2),
                ),
            ]
        )
        db.commit()

        result = tenant_directory(db)
        first_org = result["orgs"][0]

        assert result["totals"]["orgs"] == 2
        assert first_org["users"] == 2
        assert first_org["api_keys"] == 2
        assert first_org["roles"]["other"] == 1
        assert first_org["roles"]["admin"] == 1
        assert first_org["email_domains"] == 1
        assert "admin@example.com" not in repr(result)
        assert "other@example.com" not in repr(result)
        assert "viewer@second.example" not in repr(result)
        assert "private-key-1" not in repr(result)
        assert "private-key-2" not in repr(result)
        print("PASS")
    finally:
        db.close()
        engine.dispose()