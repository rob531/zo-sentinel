from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ServerIdentity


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
    identity_classes: List[IdentityClassCounts]
    families: List[IdentityFamily]
    largest_family_size: int


router = APIRouter(prefix="/api", tags=["identity"])


def canonical_drift(
    db: Session,
    identity_class: Optional[str] = None,
    limit: int = 100,
) -> Dict:
    """Summarize canonical and collapsed server identity rows."""
    if limit < 1:
        raise ValueError("limit must be at least 1")

    statement = select(
        ServerIdentity.server_id,
        ServerIdentity.identity_class,
        ServerIdentity.canonical_server_id,
        ServerIdentity.rule,
    )
    if identity_class is not None and identity_class.strip():
        statement = statement.where(
            func.lower(ServerIdentity.identity_class) == identity_class.strip().lower()
        )

    rows = db.execute(statement).all()

    class_counts: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    family_members: Dict[Tuple[str, str, str], Set[str]] = defaultdict(set)

    for server_id, row_identity_class, canonical_server_id, rule in rows:
        row_identity_class = row_identity_class or "unknown"
        canonical_server_id = canonical_server_id or ""
        rule = rule or ""

        if server_id == canonical_server_id:
            class_counts[row_identity_class][0] += 1
        else:
            class_counts[row_identity_class][1] += 1
            family_members[
                (canonical_server_id, row_identity_class, rule)
            ].add(server_id)

    identity_classes = [
        IdentityClassCounts(
            identity_class=name,
            canonical_count=counts[0],
            collapsed_count=counts[1],
        )
        for name, counts in sorted(class_counts.items())
    ]

    families = [
        IdentityFamily(
            canonical_server_id=canonical_server_id,
            member_count=len(member_ids),
            identity_class=name,
            rule=rule,
        )
        for (canonical_server_id, name, rule), member_ids in family_members.items()
    ]
    families.sort(
        key=lambda family: (
            -family.member_count,
            family.canonical_server_id,
            family.identity_class,
            family.rule,
        )
    )

    largest_family_size = families[0].member_count if families else 0

    return {
        "total_rows": len(rows),
        "identity_classes": [item.model_dump() for item in identity_classes],
        "families": [item.model_dump() for item in families[:limit]],
        "largest_family_size": largest_family_size,
    }


@router.get("/identity/canonical-drift", response_model=CanonicalDriftResponse)
def canonical_drift_endpoint(
    identity_class: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_session),
):
    return canonical_drift(db, identity_class=identity_class, limit=limit)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    local_app = FastAPI()

    @local_app.get(
        "/api/identity/canonical-drift", response_model=CanonicalDriftResponse
    )
    def local_endpoint(
        identity_class: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        db: Session = Depends(get_session),
    ):
        return canonical_drift(db, identity_class=identity_class, limit=limit)

    with SessionLocal() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="canonical-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="registry",
                    canonical_server_id="canonical-1",
                    rule="exact-match",
                ),
                ServerIdentity(
                    server_id="member-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="registry",
                    canonical_server_id="canonical-1",
                    rule="alias-match",
                ),
                ServerIdentity(
                    server_id="member-2",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="registry",
                    canonical_server_id="canonical-1",
                    rule="alias-match",
                ),
            ]
        )
        db.commit()

        def override_get_session():
            yield db

        local_app.dependency_overrides[get_session] = override_get_session
        client = TestClient(local_app)
        response = client.get("/api/identity/canonical-drift")

        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 3
        assert payload["largest_family_size"] == 2
        registry_counts = next(
            item
            for item in payload["identity_classes"]
            if item["identity_class"] == "registry"
        )
        assert registry_counts["collapsed_count"] == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()