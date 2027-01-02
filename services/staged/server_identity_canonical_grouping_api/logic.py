"""Canonical grouping computation for server identity records."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


class CanonicalGroupingMember(BaseModel):
    server_id: str
    identity_class: str
    rule: str


class CanonicalGroupingGroup(BaseModel):
    canonical_server_id: str
    member_count: int
    server_ids: List[str]
    identity_classes: List[str]
    rules: List[str]
    oldest_set_at: Optional[datetime]
    newest_updated_at: Optional[datetime]


class CanonicalGroupingResponse(BaseModel):
    identity_class: Optional[str]
    groups: List[CanonicalGroupingGroup]
    group_count: int
    total_members: int


def canonical_grouping(
    db: Session, identity_class: Optional[str] = None
) -> CanonicalGroupingResponse:
    """Group server identities by their canonical server id."""
    summary_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            func.count(),
            func.min(ServerIdentity.set_at),
            func.max(ServerIdentity.updated_at),
        ).group_by(ServerIdentity.canonical_server_id)
    ).all()

    member_rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
            ServerIdentity.identity_class,
            ServerIdentity.rule,
        ).order_by(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
        )
    ).all()

    members_by_canonical: Dict[str, List[CanonicalGroupingMember]] = {}
    for canonical_server_id, server_id, member_class, rule in member_rows:
        members_by_canonical.setdefault(canonical_server_id, []).append(
            CanonicalGroupingMember(
                server_id=server_id,
                identity_class=member_class,
                rule=rule,
            )
        )

    groups: List[CanonicalGroupingGroup] = []
    total_members = 0

    for canonical_server_id, member_count, oldest_set_at, newest_updated_at in summary_rows:
        members = members_by_canonical.get(canonical_server_id, [])
        member_classes = [member.identity_class for member in members]
        if identity_class is not None and identity_class not in member_classes:
            continue

        count = int(member_count)
        total_members += count
        groups.append(
            CanonicalGroupingGroup(
                canonical_server_id=canonical_server_id,
                member_count=count,
                server_ids=[member.server_id for member in members],
                identity_classes=member_classes,
                rules=[member.rule for member in members],
                oldest_set_at=oldest_set_at,
                newest_updated_at=newest_updated_at,
            )
        )

    return CanonicalGroupingResponse(
        identity_class=identity_class,
        groups=groups,
        group_count=len(groups),
        total_members=total_members,
    )


router = APIRouter(prefix="/api")


@router.get(
    "/identity/canonical-grouping",
    response_model=CanonicalGroupingResponse,
)
def get_canonical_grouping(
    identity_class: Optional[str] = None,
    db: Session = Depends(get_session),
) -> CanonicalGroupingResponse:
    return canonical_grouping(db, identity_class)


app = FastAPI(title="server_identity_canonical_grouping_api")
app.include_router(router)


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    base_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        ServerIdentity(
            server_id="server-a",
            base_key="base-a",
            canonical_server_id="canon-1",
            identity_class="vendor",
            identity_key="identity-a",
            rule="same-vendor",
            set_at=base_time,
            updated_at=base_time,
        ),
        ServerIdentity(
            server_id="server-b",
            base_key="base-b",
            canonical_server_id="canon-1",
            identity_class="operator",
            identity_key="identity-b",
            rule="same-operator",
            set_at=base_time.replace(hour=1),
            updated_at=base_time.replace(hour=2),
        ),
        ServerIdentity(
            server_id="server-c",
            base_key="base-c",
            canonical_server_id="canon-1",
            identity_class="host",
            identity_key="identity-c",
            rule="same-host",
            set_at=base_time.replace(hour=3),
            updated_at=base_time.replace(hour=4),
        ),
        ServerIdentity(
            server_id="server-d",
            base_key="base-d",
            canonical_server_id="canon-standalone",
            identity_class="operator",
            identity_key="identity-d",
            rule="standalone",
            set_at=base_time.replace(hour=5),
            updated_at=base_time.replace(hour=6),
        ),
    ]

    that_app = FastAPI()
    that_app.include_router(router)

    with testing_session() as db:
        db.add_all(rows)
        db.commit()
        that_app.dependency_overrides[get_session] = lambda: db
        client = TestClient(that_app)

        response = client.get("/api/identity/canonical-grouping")
        assert response.status_code == 200
        payload = response.json()
        assert payload["group_count"] == 2
        assert payload["total_members"] == 4

        canon_group = next(
            group
            for group in payload["groups"]
            if group["canonical_server_id"] == "canon-1"
        )
        assert canon_group["member_count"] == 3
        assert len(canon_group["server_ids"]) == 3

        filtered = client.get(
            "/api/identity/canonical-grouping",
            params={"identity_class": "vendor"},
        )
        assert filtered.status_code == 200
        assert filtered.json()["group_count"] == 1
        assert filtered.json()["groups"][0]["canonical_server_id"] == "canon-1"

    print("PASS")


if __name__ == "__main__":
    _self_test()