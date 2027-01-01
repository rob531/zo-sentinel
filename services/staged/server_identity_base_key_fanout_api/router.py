"""router.py -- the service's HTTP surface for base-key fanout analysis.

Exposes `router` and delegates the read-only aggregation to the real data
layer through the injected application session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import base_key_fanout

router = APIRouter(prefix="/api", tags=["server-identity"])


class FanoutGroupResponse(BaseModel):
    base_key: str
    identity_class: str
    canonical_server_id: str
    server_ids: list[str]
    member_count: int


class FanoutResponse(BaseModel):
    min_group: int
    groups: list[FanoutGroupResponse]
    total_groups: int
    total_servers: int


@router.get(
    "/identity/base-key-fanout",
    response_model=FanoutResponse,
)
def get_base_key_fanout(
    min_group: int = Query(2, ge=1),
    db: Session = Depends(get_session),
) -> FanoutResponse:
    return FanoutResponse(**base_key_fanout(db, min_group=min_group))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    that_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = test_session_factory()

    def override_get_session() -> Session:
        return test_db

    that_app.dependency_overrides[get_session] = override_get_session

    test_db.add_all(
        [
            ServerIdentity(
                server_id="srv-a",
                base_key="acme:*",
                identity_key="acme-a",
                identity_class="acme",
                canonical_server_id="canonical-a",
                rule="shared",
            ),
            ServerIdentity(
                server_id="srv-b",
                base_key="acme:*",
                identity_key="acme-b",
                identity_class="acme",
                canonical_server_id="canonical-b",
                rule="shared",
            ),
            ServerIdentity(
                server_id="srv-c",
                base_key="other:*",
                identity_key="other-c",
                identity_class="other",
                canonical_server_id="canonical-c",
                rule="unique",
            ),
            ServerIdentity(
                server_id="srv-d",
                base_key="third:*",
                identity_key="third-d",
                identity_class="third",
                canonical_server_id="canonical-d",
                rule="unique",
            ),
        ]
    )
    test_db.commit()

    response = TestClient(that_app).get(
        "/api/identity/base-key-fanout",
        params={"min_group": 2},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_groups"] == 1
    assert payload["groups"][0]["member_count"] == 2
    assert len(payload["groups"][0]["server_ids"]) == 2
    assert payload["groups"][0]["server_ids"] == sorted(
        payload["groups"][0]["server_ids"]
    )
    print("PASS")