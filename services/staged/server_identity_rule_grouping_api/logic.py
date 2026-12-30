"""Data and computation layer for server identity rule grouping."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


class RuleGroup(BaseModel):
    rule: str
    rows: int
    identity_keys: int
    canonical_ids: int
    alias_rate: float


class IdentityClassCount(BaseModel):
    identity_class: str
    rows: int


class RuleGroupingResponse(BaseModel):
    rules: List[RuleGroup]
    identity_classes: List[IdentityClassCount]


def get_rule_grouping(db: Session) -> RuleGroupingResponse:
    """Compute rule and identity-class summaries from server identities."""
    rule_rows = db.execute(
        select(
            ServerIdentity.rule,
            func.count().label("rows"),
            func.count(ServerIdentity.identity_key.distinct()).label("identity_keys"),
            func.count(ServerIdentity.canonical_server_id.distinct()).label("canonical_ids"),
            func.count(
                case(
                    (
                        ServerIdentity.canonical_server_id != ServerIdentity.server_id,
                        ServerIdentity.server_id,
                    ),
                    else_=None,
                )
            ).label("alias_rows"),
        )
        .group_by(ServerIdentity.rule)
        .order_by(ServerIdentity.rule)
    ).all()

    rules: List[RuleGroup] = []
    for rule, rows, identity_keys, canonical_ids, alias_rows in rule_rows:
        row_count = int(rows or 0)
        rules.append(
            RuleGroup(
                rule=rule or "unknown",
                rows=row_count,
                identity_keys=int(identity_keys or 0),
                canonical_ids=int(canonical_ids or 0),
                alias_rate=(int(alias_rows or 0) / row_count) if row_count else 0.0,
            )
        )

    class_rows = db.execute(
        select(ServerIdentity.identity_class, func.count().label("rows"))
        .group_by(ServerIdentity.identity_class)
        .order_by(ServerIdentity.identity_class)
    ).all()

    identity_classes = [
        IdentityClassCount(
            identity_class=identity_class or "unknown",
            rows=int(rows or 0),
        )
        for identity_class, rows in class_rows
    ]

    return RuleGroupingResponse(
        rules=rules,
        identity_classes=identity_classes,
    )


router = APIRouter()


@router.get("/api/identity/rule-groups", response_model=RuleGroupingResponse)
def rule_groups(db: Session = Depends(get_session)) -> RuleGroupingResponse:
    return get_rule_grouping(db)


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
    ServerIdentity.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="managed",
                    canonical_server_id="canonical-a",
                    rule="exact",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="managed",
                    canonical_server_id="canonical-b",
                    rule="exact",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="external",
                    canonical_server_id="canonical-c",
                    rule="fallback",
                ),
                ServerIdentity(
                    server_id="server-d",
                    base_key="base-d",
                    identity_key="identity-d",
                    identity_class="external",
                    canonical_server_id="canonical-d",
                    rule="fallback",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    with TestClient(that_app) as client:
        response = client.get("/api/identity/rule-groups")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["rules"]) == 2
        assert all(0.0 <= item["alias_rate"] <= 1.0 for item in payload["rules"])

    print("PASS")


if __name__ == "__main__":
    _self_test()