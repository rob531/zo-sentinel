from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import base_key_collisions

router = APIRouter(
    prefix="/api",
    tags=["server_identity_base_key_collisions"],
)


class CollisionBaseKeyResponse(BaseModel):
    base_key: str
    server_ids: list[str]
    distinct_server_count: int


class BaseKeyCollisionsResponse(BaseModel):
    total_identity_rows: int
    collision_base_key_count: int
    collision_base_keys: list[CollisionBaseKeyResponse]


@router.get(
    "/identity/base-key-collisions",
    response_model=BaseKeyCollisionsResponse,
)
def get_base_key_collisions(
    db: Session = Depends(get_session),
) -> BaseKeyCollisionsResponse:
    result = base_key_collisions(db)
    return BaseKeyCollisionsResponse(
        total_identity_rows=result["total_identity_rows"],
        collision_base_key_count=result["collision_base_key_count"],
        collision_base_keys=[
            CollisionBaseKeyResponse(**item)
            for item in result["collision_base_keys"]
        ],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ServerIdentity

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="k1",
                    identity_key="identity-1",
                    identity_class="server",
                    canonical_server_id="canonical-1",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="k1",
                    identity_key="identity-2",
                    identity_class="server",
                    canonical_server_id="canonical-2",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="unique-1",
                    identity_key="identity-3",
                    identity_class="server",
                    canonical_server_id="canonical-3",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="unique-2",
                    identity_key="identity-4",
                    identity_class="server",
                    canonical_server_id="canonical-4",
                    rule="test-rule",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/identity/base-key-collisions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["collision_base_key_count"] == 1
    assert len(payload["collision_base_keys"]) == 1
    assert payload["collision_base_keys"][0]["base_key"] == "k1"
    assert payload["collision_base_keys"][0]["distinct_server_count"] == 2
    print("PASS")