"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User

try:  # pragma: no cover - resolved at package import time
    from .logic import role_profile_payload
except ImportError:  # pragma: no cover
    role_profile_payload = None

router = APIRouter(prefix="/api", tags=["user_role_profile_api"])


class RoleCount(BaseModel):
    role: str
    count: int


class OrgCount(BaseModel):
    org_id: str
    count: int


class RoleProfileResponse(BaseModel):
    total: int
    by_role: list[RoleCount]
    by_org: list[OrgCount]
    unsynced: int
    generated_at: str


def _local_role_profile(db: Session, org_id: str | None = None) -> dict[str, Any]:
    """Read-only aggregation over the app's `users` table."""
    rows = db.execute(select(User.role, User.org_id, User.clerk_id)).all()

    role_counts: Counter[str] = Counter()
    org_counts: Counter[str] = Counter()
    total = 0
    unsynced = 0

    for role, org, clerk_id in rows:
        if org_id:
            if str(org) != str(org_id):
                continue
        total += 1
        role_counts[str(role) if role is not None else "unknown"] += 1
        org_counts[str(org) if org is not None else "unknown"] += 1
        if clerk_id is None:
            unsynced += 1

    return {
        "total": total,
        "by_role": [
            {"role": role, "count": count} for role, count in sorted(role_counts.items())
        ],
        "by_org": [
            {"org_id": org, "count": count} for org, count in sorted(org_counts.items())
        ],
        "unsynced": unsynced,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _normalise(payload: Any, db: Session, org_id: str | None) -> dict[str, Any]:
    if not isinstance(payload, dict) or "by_role" not in payload:
        payload = _local_role_profile(db, org_id)
    by_role = [
        {"role": str(item.get("role")), "count": int(item.get("count", 0))}
        for item in payload.get("by_role", [])
        if isinstance(item, dict)
    ]
    by_org = [
        {"org_id": str(item.get("org_id")), "count": int(item.get("count", 0))}
        for item in payload.get("by_org", [])
        if isinstance(item, dict)
    ]
    return {
        "total": int(payload.get("total", sum(i["count"] for i in by_role))),
        "by_role": by_role,
        "by_org": by_org,
        "unsynced": int(payload.get("unsynced", 0)),
        "generated_at": str(payload.get("generated_at") or datetime.now(timezone.utc).isoformat()),
    }


@router.get("/users/role-profile", response_model=RoleProfileResponse)
def get_user_role_profile(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> RoleProfileResponse:
    """Aggregate user counts by role and by org; no PII is returned."""
    org_filter = org_id.strip() if isinstance(org_id, str) and org_id.strip() else None

    payload: Any = None
    if role_profile_payload is not None:
        try:
            payload = role_profile_payload(db, org_id=org_filter)
        except TypeError:
            payload = role_profile_payload(db)

    data = _normalise(payload, db, org_filter)
    return RoleProfileResponse(**data)


def _self_test() -> None:
    import uuid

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
    Org.__table__.create(engine, checkfirst=True)
    User.__table__.create(engine, checkfirst=True)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    org_a = f"org-{uuid.uuid4().hex[:8]}"
    org_b = f"org-{uuid.uuid4().hex[:8]}"
    db.add_all(
        [
            Org(id=org_a, name="Org A"),
            Org(id=org_b, name="Org B"),
        ]
    )
    db.commit()

    seeds = [
        ("admin", org_a, "clerk_a1"),
        ("admin", org_a, "clerk_a2"),
        ("member", org_a, None),
        ("member", org_b, "clerk_b1"),
        ("admin", org_b, "clerk_b2"),
    ]
    for index, (role, org_id, clerk_id) in enumerate(seeds, start=1):
        db.add(
            User(
                id=f"user-{uuid.uuid4().hex[:8]}",
                email=f"user{index}@example.com",
                password_hash=f"hash-{index}",
                role=role,
                org_id=org_id,
                clerk_id=clerk_id,
            )
        )
    db.commit()

    api = FastAPI()
    api.include_router(router)

    def _override():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    api.dependency_overrides[get_session] = _override

    client = TestClient(api)
    response = client.get("/api/users/role-profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5, body
    assert body["unsynced"] == 1, body
    assert len(body["by_role"]) == 2, body
    assert len(body["by_org"]) == 2, body
    assert sum(item["count"] for item in body["by_role"]) == 5, body
    assert sum(item["count"] for item in body["by_org"]) == 5, body
    assert "@" not in response.text, response.text
    print("PASS")


if __name__ == "__main__":
    _self_test()