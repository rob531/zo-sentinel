"""HTTP surface for the server identity class mix service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import identity_class_mix

router = APIRouter(prefix="/api/identity", tags=["identity"])


class IdentityClassCount(BaseModel):
    identity_class: str | None
    count: int
    distinct_canonical: int


class IdentityRuleCount(BaseModel):
    rule: str | None
    count: int


class UnclassifiedServers(BaseModel):
    server_ids: list[str]
    count: int


class IdentityClassMixResponse(BaseModel):
    total: int
    by_class: list[IdentityClassCount]
    by_rule: list[IdentityRuleCount]
    unclassified: UnclassifiedServers
    canonicalisation_ratio: float
    generated_at: datetime


@router.get("/class-mix", response_model=IdentityClassMixResponse)
def get_identity_class_mix(
    db: Session = Depends(get_session),
) -> IdentityClassMixResponse:
    return IdentityClassMixResponse(**identity_class_mix(db))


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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    ServerIdentity.__table__.create(engine)

    with SessionLocal() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="exact",
                    canonical_server_id="canonical-1",
                    rule="rule-1",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="exact",
                    canonical_server_id="canonical-1",
                    rule="rule-2",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-3",
                    identity_key="identity-3",
                    identity_class="fuzzy",
                    canonical_server_id="canonical-3",
                    rule="rule-2",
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

    response = TestClient(test_app).get("/api/identity/class-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert any(item["identity_class"] == "exact" and item["count"] == 2
               for item in payload["by_class"])
    assert payload["canonicalisation_ratio"] == 2 / 3
    print("PASS")


if __name__ == "__main__":
    _self_test()