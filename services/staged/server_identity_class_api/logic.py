"""Data and computation layer for the server identity class API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry, ServerIdentity


def identity_class_summary(db: Session) -> Dict[str, Any]:
    """Build identity-class statistics from the authoritative application tables."""
    total_rows, distinct_servers = db.execute(
        select(
            func.count(ServerIdentity.server_id),
            func.count(func.distinct(ServerIdentity.server_id)),
        )
    ).one()

    class_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count(ServerIdentity.server_id).label("rows"),
            func.count(func.distinct(ServerIdentity.server_id)).label("distinct_servers"),
            func.count(func.distinct(ServerIdentity.canonical_server_id)).label(
                "distinct_canonical_ids"
            ),
            func.count(McpServerRegistry.server_id).label("registry_present"),
        )
        .select_from(ServerIdentity)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == ServerIdentity.server_id,
        )
        .group_by(ServerIdentity.identity_class)
        .order_by(
            func.count(ServerIdentity.server_id).desc(),
            ServerIdentity.identity_class.asc(),
        )
    ).all()

    total_identity_rows = int(total_rows or 0)
    classes: List[Dict[str, Any]] = []
    for identity_class, rows, class_servers, canonical_ids, registry_present in class_rows:
        row_count = int(rows or 0)
        classes.append(
            {
                "identity_class": str(identity_class),
                "rows": row_count,
                "distinct_servers": int(class_servers or 0),
                "distinct_canonical_ids": int(canonical_ids or 0),
                "share": float(row_count / total_identity_rows)
                if total_identity_rows
                else 0.0,
                "registry_present": int(registry_present or 0),
            }
        )

    rule_rows = db.execute(
        select(ServerIdentity.rule, func.count(ServerIdentity.server_id))
        .group_by(ServerIdentity.rule)
        .order_by(
            func.count(ServerIdentity.server_id).desc(),
            ServerIdentity.rule.asc(),
        )
    ).all()

    rules = [
        {"rule": str(rule), "rows": int(rows or 0)}
        for rule, rows in rule_rows
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_identity_rows": total_identity_rows,
        "distinct_servers": int(distinct_servers or 0),
        "classes": classes,
        "rules": rules,
    }


get_identity_class_summary = identity_class_summary


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    class IdentityClassItem(BaseModel):
        identity_class: str
        rows: int
        distinct_servers: int
        distinct_canonical_ids: int
        share: float
        registry_present: int

    class RuleCount(BaseModel):
        rule: str
        rows: int

    class IdentityClassesResponse(BaseModel):
        generated_at: str
        total_identity_rows: int
        distinct_servers: int
        classes: list[IdentityClassItem]
        rules: list[RuleCount]

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    ServerIdentity.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)

    db = TestingSession()
    db.add_all(
        [
            ServerIdentity(
                server_id="server-majority-1",
                base_key="base-web",
                identity_key="identity-web-1",
                identity_class="web",
                canonical_server_id="canonical-web-1",
                rule="web-rule",
            ),
            ServerIdentity(
                server_id="server-majority-2",
                base_key="base-web",
                identity_key="identity-web-2",
                identity_class="web",
                canonical_server_id="canonical-web-2",
                rule="web-rule",
            ),
            ServerIdentity(
                server_id="server-tool-1",
                base_key="base-tool",
                identity_key="identity-tool-1",
                identity_class="tool",
                canonical_server_id="canonical-tool-1",
                rule="tool-rule",
            ),
            McpServerRegistry(
                server_id="server-majority-1",
                name="Registered majority server",
                risk_tier="low",
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get(
        "/api/identity/classes",
        response_model=IdentityClassesResponse,
    )
    def read_identity_classes(db: Session = Depends(get_session)):
        return identity_class_summary(db)

    that_app.dependency_overrides[get_session] = lambda: db

    try:
        response = TestClient(that_app).get("/api/identity/classes")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["classes"]) == 2
        majority = next(
            item for item in payload["classes"] if item["identity_class"] == "web"
        )
        assert majority["rows"] == 2
        assert abs(sum(item["share"] for item in payload["classes"]) - 1.0) < 1e-9
        print("PASS")
    finally:
        db.close()
        engine.dispose()