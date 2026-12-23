"""HTTP surface for canonical server-identity class distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import identity_class_distribution as _get_distribution
except ImportError:
    try:
        from .logic import get_identity_class_distribution as _get_distribution
    except ImportError:
        from .logic import get_class_distribution as _get_distribution

router = APIRouter(prefix="/api/identity", tags=["identity"])


class IdentityClassCount(BaseModel):
    identity_class: str
    count: int


class RuleCount(BaseModel):
    rule: str
    count: int


class CanonicalCluster(BaseModel):
    canonical_server_id: str
    members: int


class IdentityClassDistributionResponse(BaseModel):
    total: int
    distinct_identity_keys: int
    distinct_canonical_ids: int
    alias_ratio: float
    by_identity_class: list[IdentityClassCount]
    by_rule: list[RuleCount]
    largest_clusters: list[CanonicalCluster]


@router.get(
    "/class-distribution",
    response_model=IdentityClassDistributionResponse,
)
def get_class_distribution(
    db: Session = Depends(get_session),
) -> IdentityClassDistributionResponse:
    return IdentityClassDistributionResponse(**_get_distribution(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ServerIdentity

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="example.com",
                    identity_class="protocol",
                    identity_key="alias-1",
                    canonical_server_id="c1",
                    rule="base-key",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="example.com",
                    identity_class="protocol",
                    identity_key="alias-2",
                    canonical_server_id="c1",
                    rule="base-key",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="other.example",
                    identity_class="community",
                    identity_key="alias-3",
                    canonical_server_id="c2",
                    rule="manual",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/identity/class-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["distinct_canonical_ids"] == 2
    assert payload["alias_ratio"] > 0
    assert len(payload["by_identity_class"]) >= 1
    assert payload["largest_clusters"][0]["canonical_server_id"] == "c1"

    print("PASS")