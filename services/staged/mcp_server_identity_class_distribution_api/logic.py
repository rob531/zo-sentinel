"""Identity class distribution over the real MCP server registry."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry, ServerIdentity


def identity_class_distribution(db: Session) -> Dict[str, object]:
    """Return identity classes grouped by class and rule with registry totals."""
    total_servers = int(
        db.execute(select(func.count()).select_from(McpServerRegistry)).scalar_one()
    )

    rows = db.execute(
        select(
            ServerIdentity.identity_class,
            ServerIdentity.rule,
            func.count(McpServerRegistry.server_id),
        )
        .select_from(McpServerRegistry)
        .outerjoin(
            ServerIdentity,
            ServerIdentity.server_id == McpServerRegistry.server_id,
        )
        .where(ServerIdentity.identity_class.is_not(None))
        .group_by(ServerIdentity.identity_class, ServerIdentity.rule)
        .order_by(ServerIdentity.identity_class, ServerIdentity.rule)
    ).all()

    classes: List[Dict[str, object]] = [
        {
            "identity_class": identity_class,
            "rule": rule,
            "servers": int(servers),
        }
        for identity_class, rule, servers in rows
    ]
    classed = sum(int(item["servers"]) for item in classes)

    return {
        "classes": classes,
        "totals": {
            "servers": total_servers,
            "classed": classed,
            "unclassed": total_servers - classed,
        },
    }


def __main__() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    ServerIdentity.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server 1",
                    risk_tier="low",
                    trust_score=0.9,
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server 2",
                    risk_tier="medium",
                    trust_score=0.8,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Server 3",
                    risk_tier="high",
                    trust_score=0.5,
                ),
                McpServerRegistry(
                    server_id="server-4",
                    name="Server 4",
                    risk_tier="low",
                    trust_score=0.7,
                ),
            ]
        )
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="example.com",
                    canonical_server_id="server-1",
                    identity_class="ALIAS",
                    identity_key="alias-one",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="example.org",
                    canonical_server_id="server-2",
                    identity_class="ALIAS",
                    identity_key="alias-two",
                    rule="alias",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="canonical.example",
                    canonical_server_id="server-3",
                    identity_class="CANONICAL",
                    identity_key="canonical-three",
                    rule="canonical",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/identity/classes")
    def identity_classes(db: Session = Depends(get_session)):
        return identity_class_distribution(db)

    response = TestClient(that_app).get("/api/identity/classes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["servers"] == 4
    assert any(
        item["identity_class"] == "ALIAS" and item["servers"] == 2
        for item in payload["classes"]
    )
    print("PASS")


if __name__ == "__main__":
    __main__()