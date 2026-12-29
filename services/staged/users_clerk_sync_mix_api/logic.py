"""Logic layer for the users clerk sync mix service."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


def get_users_clerk_sync_mix(db: Session) -> Dict[str, object]:
    """Aggregate clerk synchronization state for all users."""
    total_users = int(db.scalar(select(func.count(User.id))) or 0)

    role_rows = db.execute(
        select(User.role, func.count(User.id)).group_by(User.role)
    ).all()
    roles: List[Dict[str, object]] = [
        {"role": str(role) if role is not None else "none", "count": int(count)}
        for role, count in role_rows
    ]

    synced_via_rows = db.execute(
        select(User.clerk_synced_via, func.count(User.id)).group_by(
            User.clerk_synced_via
        )
    ).all()
    synced_via: List[Dict[str, object]] = [
        {
            "source": str(source) if source is not None else "none",
            "count": int(count),
        }
        for source, count in synced_via_rows
    ]

    missing_clerk_id = int(
        db.scalar(
            select(func.count(User.id)).where(User.clerk_id.is_(None))
        )
        or 0
    )
    missing_clerk_created_at = int(
        db.scalar(
            select(func.count(User.id)).where(User.clerk_created_at.is_(None))
        )
        or 0
    )
    clerk_after_created_at = int(
        db.scalar(
            select(func.count(User.id)).where(
                User.clerk_created_at.is_not(None)
                & (User.clerk_created_at > User.created_at)
            )
        )
        or 0
    )

    return {
        "total_users": total_users,
        "roles": roles,
        "synced_via": synced_via,
        "missing_clerk_id": missing_clerk_id,
        "missing_clerk_created_at": missing_clerk_created_at,
        "clerk_after_created_at": clerk_after_created_at,
    }


users_clerk_sync_mix = get_users_clerk_sync_mix
get_clerk_sync_mix = get_users_clerk_sync_mix


if __name__ == "__main__":
    from datetime import datetime, timedelta

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime(2024, 1, 1, 12, 0, 0)
    with SessionLocal() as session:
        session.add(Org(id=1, name="self-test"))
        session.add_all(
            [
                User(
                    id=1,
                    email="one@example.test",
                    org_id=1,
                    password_hash="hash",
                    role="admin",
                    created_at=now,
                    clerk_id="clerk-1",
                    clerk_synced_via="api",
                    clerk_created_at=now + timedelta(minutes=1),
                ),
                User(
                    id=2,
                    email="two@example.test",
                    org_id=1,
                    password_hash="hash",
                    role="admin",
                    created_at=now,
                    clerk_id="clerk-2",
                    clerk_synced_via="api",
                    clerk_created_at=now,
                ),
                User(
                    id=3,
                    email="three@example.test",
                    org_id=1,
                    password_hash="hash",
                    role="member",
                    created_at=now,
                    clerk_id="clerk-3",
                    clerk_synced_via=None,
                    clerk_created_at=None,
                ),
                User(
                    id=4,
                    email="four@example.test",
                    org_id=1,
                    password_hash="hash",
                    role="member",
                    created_at=now,
                    clerk_id=None,
                    clerk_synced_via="web",
                    clerk_created_at=now,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/users/clerk-sync-mix")
    def clerk_sync_mix(db: Session = Depends(get_session)):
        return get_users_clerk_sync_mix(db)

    from fastapi.testclient import TestClient

    response = TestClient(local_app).get("/api/users/clerk-sync-mix")
    result = response.json()
    assert response.status_code == 200
    assert result["total_users"] == 4
    assert len(result["roles"]) == 2
    assert result["missing_clerk_id"] == 1
    assert result["clerk_after_created_at"] == 1
    print("PASS")