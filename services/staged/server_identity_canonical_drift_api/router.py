"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting and delegates identity-family rollup
calculations to the service logic layer.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

try:
    from .logic import canonical_drift as _canonical_drift
except ImportError:
    try:
        from .logic import get_canonical_drift as _canonical_drift
    except ImportError:
        _canonical_drift = None

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassCounts(BaseModel):
    identity_class: str
    canonical_count: int
    collapsed_count: int


class IdentityFamily(BaseModel):
    canonical_server_id: str
    member_count: int
    identity_class: str
    rule: str


class CanonicalDriftResponse(BaseModel):
    total_rows: int
    identity_classes: list[IdentityClassCounts]
    families: list[IdentityFamily]
    largest_family_size: int


def _query_canonical_drift(
    db: Session,
    identity_class: str | None,
    limit: int,
) -> dict[str, Any]:
    query = select(ServerIdentity)
    if identity_class is not None:
        query = query.where(
            func.lower(ServerIdentity.identity_class)
            == func.lower(identity_class)
        )

    rows = list(db.execute(query).scalars())

    class_counts: dict[str, dict[str, int]] = {}
    collapsed_members: dict[str, set[str]] = {}
    family_metadata: dict[str, tuple[str, str]] = {}

    for row in rows:
        counts = class_counts.setdefault(
            row.identity_class,
            {"canonical_count": 0, "collapsed_count": 0},
        )
        if row.server_id == row.canonical_server_id:
            counts["canonical_count"] += 1
        else:
            counts["collapsed_count"] += 1
            collapsed_members.setdefault(row.canonical_server_id, set()).add(
                row.server_id
            )
            family_metadata.setdefault(
                row.canonical_server_id,
                (row.identity_class, row.rule),
            )

    families = [
        {
            "canonical_server_id": canonical_server_id,
            "member_count": len(member_ids),
            "identity_class": family_metadata[canonical_server_id][0],
            "rule": family_metadata[canonical_server_id][1],
        }
        for canonical_server_id, member_ids in collapsed_members.items()
    ]
    families.sort(
        key=lambda family: (
            -family["member_count"],
            family["canonical_server_id"],
        )
    )
    families = families[:limit]

    largest_family_size = max(
        (family["member_count"] for family in families),
        default=0,
    )

    return {
        "total_rows": len(rows),
        "identity_classes": [
            {
                "identity_class": name,
                "canonical_count": counts["canonical_count"],
                "collapsed_count": counts["collapsed_count"],
            }
            for name, counts in sorted(class_counts.items())
        ],
        "families": families,
        "largest_family_size": largest_family_size,
    }


@router.get(
    "/identity/canonical-drift",
    response_model=CanonicalDriftResponse,
)
def get_canonical_drift(
    identity_class: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1),
    db: Session = Depends(get_session),
) -> CanonicalDriftResponse:
    if _canonical_drift is not None:
        result = _canonical_drift(
            db,
            identity_class=identity_class,
            limit=limit,
        )
    else:
        result = _query_canonical_drift(db, identity_class, limit)

    return CanonicalDriftResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    test_db.add_all(
        [
            ServerIdentity(
                base_key="base-a",
                canonical_server_id="canonical-a",
                identity_class="dns",
                identity_key="key-a",
                rule="exact",
                server_id="canonical-a",
            ),
            ServerIdentity(
                base_key="base-b",
                canonical_server_id="canonical-a",
                identity_class="dns",
                identity_key="key-b",
                rule="alias",
                server_id="server-b",
            ),
            ServerIdentity(
                base_key="base-c",
                canonical_server_id="canonical-a",
                identity_class="dns",
                identity_key="key-c",
                rule="alias",
                server_id="server-c",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/identity/canonical-drift",
        params={"identity_class": "DNS"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert payload["largest_family_size"] == 2
    assert payload["identity_classes"][0]["collapsed_count"] == 2
    print("PASS")