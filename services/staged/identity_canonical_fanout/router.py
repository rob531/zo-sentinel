"""HTTP surface for the identity canonical fanout service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import compute_canonical_fanout

router = APIRouter(prefix="/api", tags=["identity-canonical-fanout"])


class CanonicalFanoutGroup(BaseModel):
    canonical_server_id: str
    identity_class: str
    rule: str
    member_count: int
    members: list[str]


class CanonicalFanoutResponse(BaseModel):
    generated_at: str
    total_rows: int
    canonical_count: int
    multi_member_count: int
    groups: list[CanonicalFanoutGroup]


@router.get(
    "/identity/canonical-fanout",
    response_model=CanonicalFanoutResponse,
)
def get_canonical_fanout(
    db: Session = Depends(get_session),
) -> CanonicalFanoutResponse:
    groups = compute_canonical_fanout(db)
    total_rows = db.execute(
        select(func.count()).select_from(ServerIdentity)
    ).scalar_one()

    return CanonicalFanoutResponse(
        generated_at=datetime.now(timezone.utc).isoformat(),
        total_rows=int(total_rows),
        canonical_count=len(groups),
        multi_member_count=sum(
            1 for group in groups if int(group["member_count"]) > 1
        ),
        groups=[CanonicalFanoutGroup(**group) for group in groups],
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="host",
                    canonical_server_id="canonical-one",
                    rule="same-host",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="host",
                    canonical_server_id="canonical-one",
                    rule="same-host",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="host",
                    canonical_server_id="canonical-one",
                    rule="same-host",
                ),
                ServerIdentity(
                    server_id="server-d",
                    base_key="base-d",
                    identity_key="identity-d",
                    identity_class="host",
                    canonical_server_id="canonical-two",
                    rule="same-host",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/identity/canonical-fanout")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["groups"]) == 2
    assert payload["groups"][0]["member_count"] == 3
    assert len(payload["groups"][0]["members"]) == 3
    assert payload["multi_member_count"] == 1
    print("PASS")