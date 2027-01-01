"""logic.py -- identity-resolution rule coverage computation."""

from __future__ import annotations

from typing import Dict, List

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ServerIdentity


class RuleCoverageItem(BaseModel):
    rule: str
    identity_class: str
    rows: int
    canonical_servers: int


class RuleCoverageResponse(BaseModel):
    total_rows: int
    rules: List[RuleCoverageItem]


def rule_coverage(db: Session) -> Dict[str, object]:
    """Summarise ServerIdentity rows grouped by rule and identity class."""
    grouped_rows = db.execute(
        select(
            ServerIdentity.rule,
            ServerIdentity.identity_class,
            func.count(),
            func.count(func.distinct(ServerIdentity.canonical_server_id)),
        )
        .group_by(ServerIdentity.rule, ServerIdentity.identity_class)
        .order_by(func.count().desc())
    ).all()

    rules = [
        {
            "rule": rule,
            "identity_class": identity_class,
            "rows": int(rows),
            "canonical_servers": int(canonical_servers),
        }
        for rule, identity_class, rows, canonical_servers in grouped_rows
    ]

    return {
        "total_rows": sum(item["rows"] for item in rules),
        "rules": rules,
    }


identity_rule_coverage = rule_coverage


def _self_test() -> None:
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
                    server_id="self-test-1",
                    base_key="base-1",
                    canonical_server_id="canonical-1",
                    identity_class="host",
                    identity_key="identity-1",
                    rule="dns",
                ),
                ServerIdentity(
                    server_id="self-test-2",
                    base_key="base-2",
                    canonical_server_id="canonical-2",
                    identity_class="host",
                    identity_key="identity-2",
                    rule="dns",
                ),
                ServerIdentity(
                    server_id="self-test-3",
                    base_key="base-3",
                    canonical_server_id="canonical-3",
                    identity_class="certificate",
                    identity_key="identity-3",
                    rule="tls",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get(
        "/api/identity/rule-coverage",
        response_model=RuleCoverageResponse,
    )
    def identity_rule_coverage_route(db: Session = Depends(get_session)):
        return rule_coverage(db)

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/identity/rule-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 3
        assert len(payload["rules"]) == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()