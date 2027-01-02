"""HTTP surface for the identity class/rule rollup service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ServerIdentity

from .logic import identity_class_rule_rollup

router = APIRouter(prefix="/api", tags=["identity"])


class ClassRollupItem(BaseModel):
    identity_class: str
    rule: str | None
    row_count: int
    distinct_servers: int
    distinct_canonical: int
    share: float
    newest_updated_at: str | None


class ClassTotalItem(BaseModel):
    identity_class: str
    distinct_canonical: int
    distinct_servers: int


class IdentityClassRuleRollupResponse(BaseModel):
    total_servers: int
    total_classes: int
    classes: list[ClassRollupItem]
    class_totals: list[ClassTotalItem]


@router.get(
    "/identity/class-rollup",
    response_model=IdentityClassRuleRollupResponse,
)
def get_identity_class_rule_rollup(
    identity_class: str | None = None,
    db: Session = Depends(get_session),
) -> IdentityClassRuleRollupResponse:
    result = identity_class_rule_rollup(db, identity_class)
    if isinstance(result, IdentityClassRuleRollupResponse):
        return result
    if isinstance(result, dict):
        return IdentityClassRuleRollupResponse(**result)
    return IdentityClassRuleRollupResponse.model_validate(result)


def _self_test() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="rule-1",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-2",
                    identity_key="identity-2",
                    identity_class="alpha",
                    canonical_server_id="canonical-2",
                    rule="rule-1",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-3",
                    identity_key="identity-3",
                    identity_class="alpha",
                    canonical_server_id="canonical-3",
                    rule="rule-2",
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="base-4",
                    identity_key="identity-4",
                    identity_class="beta",
                    canonical_server_id="canonical-3",
                    rule="rule-2",
                ),
                ServerIdentity(
                    server_id="server-5",
                    base_key="base-5",
                    identity_key="identity-5",
                    identity_class="beta",
                    canonical_server_id="canonical-4",
                    rule="rule-2",
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: db

        with TestClient(test_app) as client:
            response = client.get("/api/identity/class-rollup")
            assert response.status_code == 200
            payload = response.json()

        assert payload["total_servers"] == 5
        assert payload["total_classes"] == 2

        alpha_rule_one = next(
            item
            for item in payload["classes"]
            if item["identity_class"] == "alpha" and item["rule"] == "rule-1"
        )
        assert alpha_rule_one["row_count"] == 2
        assert alpha_rule_one["distinct_canonical"] == 2

        class_names = {item["identity_class"] for item in payload["class_totals"]}
        assert class_names == {"alpha", "beta"}

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()