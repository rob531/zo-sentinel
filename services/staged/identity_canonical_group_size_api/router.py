"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the identity canonical-group-size service. Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are relative so promotion does not require rewrites.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import canonical_group_size

router = APIRouter(prefix="/api/identity", tags=["identity"])


class CanonicalGroup(BaseModel):
    canonical_server_id: str
    member_count: int
    member_server_ids: list[str]
    identity_classes: list[str]
    rules: list[str]


class CanonicalGroupSizeResponse(BaseModel):
    canonical_count: int
    largest_group: int
    groups: list[CanonicalGroup]


@router.get(
    "/canonical-group-size",
    response_model=CanonicalGroupSizeResponse,
)
def get_canonical_group_size(
    db: Session = Depends(get_session),
) -> CanonicalGroupSizeResponse:
    result = canonical_group_size(db)
    return CanonicalGroupSizeResponse(**result)


def _self_test() -> None:
    from fastapi import FastAPI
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
    testing_session = sessionmaker(bind=engine)()

    try:
        testing_session.add_all(
            [
                ServerIdentity(
                    server_id="s1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="class-a",
                    canonical_server_id="canon-1",
                    rule="rule-a",
                ),
                ServerIdentity(
                    server_id="s2",
                    base_key="base-2",
                    identity_key="identity-2",
                    identity_class="class-b",
                    canonical_server_id="canon-1",
                    rule="rule-b",
                ),
                ServerIdentity(
                    server_id="s3",
                    base_key="base-3",
                    identity_key="identity-3",
                    identity_class="class-a",
                    canonical_server_id="canon-2",
                    rule="rule-a",
                ),
            ]
        )
        testing_session.commit()

        that_app = FastAPI()
        that_app.include_router(router)

        def override_get_session():
            yield testing_session

        that_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(that_app).get("/api/identity/canonical-group-size")
        assert response.status_code == 200
        payload = response.json()
        assert payload["canonical_count"] == 2
        assert payload["largest_group"] == 2
        canon_1 = next(
            group
            for group in payload["groups"]
            if group["canonical_server_id"] == "canon-1"
        )
        assert set(canon_1["member_server_ids"]) == {"s1", "s2"}
        print("PASS")
    finally:
        testing_session.close()
        engine.dispose()


if __name__ == "__main__":
    _self_test()