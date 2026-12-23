"""HTTP surface for canonical server-identity divergence reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import canonical_divergence

router = APIRouter(
    prefix="/api/identity",
    tags=["server-identity"],
)


class IdentityClassCount(BaseModel):
    identity_class: str
    count: int


class RuleCount(BaseModel):
    rule: str
    count: int


class DivergentServer(BaseModel):
    server_id: str
    canonical_server_id: str
    identity_class: str
    rule: str
    registry_name: str | None = None


class CanonicalDivergenceResponse(BaseModel):
    divergent_total: int
    by_identity_class: list[IdentityClassCount]
    by_rule: list[RuleCount]
    sample: list[DivergentServer]


@router.get(
    "/canonical-divergence",
    response_model=CanonicalDivergenceResponse,
)
def get_canonical_divergence(
    server_id: str | None = None,
    db: Session = Depends(get_session),
) -> CanonicalDivergenceResponse:
    result = canonical_divergence(db, server_id=server_id)
    return CanonicalDivergenceResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry, ServerIdentity

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    ServerIdentity.metadata.create_all(
        test_engine,
        tables=[McpServerRegistry.__table__, ServerIdentity.__table__],
    )

    with SessionLocal() as session:
        for server_id, name in (
            ("server-a", "Server A"),
            ("server-b", "Server B"),
            ("server-c", "Server C"),
            ("server-d", "Server D"),
        ):
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=name,
                )
            )

        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="host",
                    canonical_server_id="server-a",
                    rule="self",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="host",
                    canonical_server_id="server-b",
                    rule="self",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="package",
                    canonical_server_id="server-a",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-d",
                    base_key="base-d",
                    identity_key="identity-d",
                    identity_class="package",
                    canonical_server_id="server-a",
                    rule="redirect",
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
        response = client.get("/api/identity/canonical-divergence")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["divergent_total"] == 2, payload
        assert {
            "identity_class": "package",
            "count": 2,
        } in payload["by_identity_class"], payload
        assert len(payload["sample"]) == 2, payload

    print("PASS")