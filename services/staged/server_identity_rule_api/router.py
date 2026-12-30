"""HTTP surface for the server identity rule distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import rule_distribution

router = APIRouter(prefix="/api/server-identity", tags=["server-identity"])


class RuleCount(BaseModel):
    rule: str
    servers: int
    share: float


class RuleDistributionResponse(BaseModel):
    rules: list[RuleCount]
    total: int
    distinct_rules: int


@router.get("/rules", response_model=RuleDistributionResponse)
def get_rules(db: Session = Depends(get_session)) -> RuleDistributionResponse:
    return RuleDistributionResponse(**rule_distribution(db))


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
    TestingSession = sessionmaker(bind=engine)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestingSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    base_key="registry/npm/one",
                    canonical_server_id="canonical-one",
                    identity_class="package",
                    identity_key="one",
                    rule="npm_name",
                    server_id="server-1",
                ),
                ServerIdentity(
                    base_key="registry/npm/two",
                    canonical_server_id="canonical-two",
                    identity_class="package",
                    identity_key="two",
                    rule="npm_name",
                    server_id="server-2",
                ),
                ServerIdentity(
                    base_key="registry/pypi/one",
                    canonical_server_id="canonical-three",
                    identity_class="package",
                    identity_key="three",
                    rule="pypi_name",
                    server_id="server-3",
                ),
                ServerIdentity(
                    base_key="https://example.test/one",
                    canonical_server_id="canonical-four",
                    identity_class="url",
                    identity_key="example.test",
                    rule="url_host",
                    server_id="server-4",
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/server-identity/rules")
        assert response.status_code == 200
        payload = response.json()
        assert payload["distinct_rules"] == 3
        assert payload["total"] == 4
        counts = [item["servers"] for item in payload["rules"]]
        assert counts == sorted(counts, reverse=True)

    print("PASS")


if __name__ == "__main__":
    _self_test()