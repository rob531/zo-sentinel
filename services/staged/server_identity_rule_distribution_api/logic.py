"""Logic for server identity rule distribution."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def _format_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def rule_distribution(db: Session) -> Dict[str, Any]:
    """Return distinct server and canonical-server counts grouped by rule."""
    rows = db.execute(
        select(
            ServerIdentity.rule,
            func.count(func.distinct(ServerIdentity.server_id)),
            func.count(func.distinct(ServerIdentity.canonical_server_id)),
            func.max(ServerIdentity.updated_at),
        )
        .group_by(ServerIdentity.rule)
        .order_by(ServerIdentity.rule)
    ).all()

    rules: List[Dict[str, Any]] = [
        {
            "rule": str(rule),
            "servers": int(server_count),
            "canonical_servers": int(canonical_server_count),
            "last_updated_at": _format_timestamp(last_updated_at),
        }
        for rule, server_count, canonical_server_count, last_updated_at in rows
    ]
    return {"total_rules": len(rules), "rules": rules}


def get_rule_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility name for routers importing a get_* function."""
    return rule_distribution(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-1",
                    identity_key="identity-1",
                    identity_class="class-1",
                    canonical_server_id="canonical-1",
                    rule="rule-a",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-2",
                    identity_key="identity-2",
                    identity_class="class-2",
                    canonical_server_id="canonical-1",
                    rule="rule-a",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-3",
                    identity_key="identity-3",
                    identity_class="class-3",
                    canonical_server_id="canonical-2",
                    rule="rule-b",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()

    @that_app.get("/api/server-identity/rule-distribution")
    def distribution(db: Session = Depends(get_session)):
        return rule_distribution(db)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/server-identity/rule-distribution")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rules"] == 2
    assert payload["rules"][0]["canonical_servers"] == 1
    print("PASS")