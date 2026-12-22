"""logic.py -- identity-collision visibility service.

Provides the computation and FastAPI entry points for exposing server identity
collisions from the application database.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


class IdentityCollision(BaseModel):
    canonical_server_id: str
    member_count: int
    base_keys: list[str]
    identity_classes: list[str]
    last_updated: str


class IdentityCollisionResponse(BaseModel):
    total_collisions: int
    collisions: list[IdentityCollision]


def _timestamp_text(value: Any) -> str:
    """Convert a database timestamp to a stable string representation."""
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def get_identity_collisions(
    db: Session, limit: int = 50
) -> IdentityCollisionResponse:
    """Find canonical servers associated with multiple distinct identities.

    A canonical server is a collision when it has more than one distinct
    ``base_key`` or more than one distinct ``identity_key``.  The total is
    calculated before applying the response limit.
    """
    limit = max(1, min(int(limit), 200))

    canonical = ServerIdentity.canonical_server_id
    member_count = func.count(func.distinct(ServerIdentity.server_id)).label(
        "member_count"
    )

    grouped = db.execute(
        select(
            canonical,
            member_count,
            func.count(func.distinct(ServerIdentity.base_key)).label(
                "base_key_count"
            ),
            func.count(func.distinct(ServerIdentity.identity_key)).label(
                "identity_key_count"
            ),
        )
        .group_by(canonical)
        .having(
            or_(
                func.count(func.distinct(ServerIdentity.base_key)) > 1,
                func.count(func.distinct(ServerIdentity.identity_key)) > 1,
            )
        )
        .order_by(member_count.desc(), canonical.asc())
    ).all()

    total_collisions = len(grouped)
    selected = grouped[:limit]
    canonical_ids = [str(row.canonical_server_id) for row in selected]

    details: dict[str, list[ServerIdentity]] = {}
    if canonical_ids:
        detail_rows = db.execute(
            select(ServerIdentity).where(canonical.in_(canonical_ids))
        ).scalars().all()
        for detail in detail_rows:
            key = str(detail.canonical_server_id)
            details.setdefault(key, []).append(detail)

    collisions: list[IdentityCollision] = []
    for row in selected:
        key = str(row.canonical_server_id)
        members = details.get(key, [])
        base_keys = sorted(
            {str(member.base_key) for member in members if member.base_key is not None}
        )
        identity_classes = sorted(
            {
                str(member.identity_class)
                for member in members
                if member.identity_class is not None
            }
        )
        last_updated = max(
            (member.updated_at for member in members if member.updated_at is not None),
            default=None,
        )
        collisions.append(
            IdentityCollision(
                canonical_server_id=key,
                member_count=int(row.member_count),
                base_keys=base_keys,
                identity_classes=identity_classes,
                last_updated=_timestamp_text(last_updated),
            )
        )

    return IdentityCollisionResponse(
        total_collisions=total_collisions,
        collisions=collisions,
    )


router = APIRouter(prefix="/api")


@router.get(
    "/identity/collisions",
    response_model=IdentityCollisionResponse,
    summary="List server identity collisions",
)
def identity_collisions_endpoint(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_session),
) -> IdentityCollisionResponse:
    return get_identity_collisions(db, limit=limit)


app = FastAPI(title="Server Identity Collision API")
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="host",
                    canonical_server_id="canon-1",
                    rule="test",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="container",
                    canonical_server_id="canon-1",
                    rule="test",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="host",
                    canonical_server_id="canon-2",
                    rule="test",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/identity/collisions")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_collisions"] == 1
        assert len(payload["collisions"]) == 1
        collision = payload["collisions"][0]
        assert collision["canonical_server_id"] == "canon-1"
        assert collision["member_count"] == 2
        assert collision["base_keys"] == ["base-a", "base-b"]

    print("PASS")