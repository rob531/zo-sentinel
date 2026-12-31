"""Logic for the per-organisation user, API-key, and server-tier rollup."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, McpServerRegistry, Org, User


def get_org_rollup(db: Session) -> Dict[str, Any]:
    """Build organisation rollups from the authoritative application tables."""
    org_rows = db.execute(
        select(Org.id, Org.name, Org.created_at).order_by(Org.id)
    ).all()

    user_rows = db.execute(
        select(User.org_id, User.role, func.count(User.id))
        .group_by(User.org_id, User.role)
        .order_by(User.org_id, User.role)
    ).all()

    key_rows = db.execute(
        select(
            ApiKey.org_id,
            func.count(ApiKey.id),
            func.min(ApiKey.created_at),
        )
        .group_by(ApiKey.org_id)
    ).all()

    tier_rows = db.execute(
        select(McpServerRegistry.risk_tier, func.count(McpServerRegistry.server_id))
        .group_by(McpServerRegistry.risk_tier)
        .order_by(McpServerRegistry.risk_tier)
    ).all()

    total_users = int(
        db.execute(select(func.count(User.id))).scalar_one()
    )
    total_api_keys = int(
        db.execute(select(func.count(ApiKey.id))).scalar_one()
    )

    users_by_org: Dict[Any, Dict[str, int]] = {}
    for org_id, role, count in user_rows:
        users_by_org.setdefault(org_id, {})[role or "unknown"] = int(count)

    keys_by_org: Dict[Any, Dict[str, Any]] = {
        org_id: {
            "api_key_count": int(count),
            "oldest_key_created_at": oldest_created_at,
        }
        for org_id, count, oldest_created_at in key_rows
    }

    # The registry has no organisation key. Its tiers are therefore a global
    # inventory and are exposed on every organisation rollup.
    servers_by_tier: Dict[str, int] = {
        tier or "unknown": int(count) for tier, count in tier_rows
    }

    organisations: list[Dict[str, Any]] = []
    for org_id, org_name, created_at in org_rows:
        role_breakdown = users_by_org.get(org_id, {})
        key_data = keys_by_org.get(
            org_id,
            {"api_key_count": 0, "oldest_key_created_at": None},
        )
        organisations.append(
            {
                "org_id": org_id,
                "org_name": org_name,
                "created_at": created_at,
                "user_count": sum(role_breakdown.values()),
                "role_breakdown": role_breakdown,
                "api_key_count": key_data["api_key_count"],
                "oldest_key_created_at": key_data["oldest_key_created_at"],
                "servers_by_tier": dict(servers_by_tier),
            }
        )

    return {
        "total_orgs": len(organisations),
        "total_users": total_users,
        "total_api_keys": total_api_keys,
        "orgs": organisations,
    }


def compute_org_rollup(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers using the computation-style API."""
    return get_org_rollup(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    ApiKey.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    db.add_all(
        [
            Org(id="org-admin", name="Admin Org"),
            Org(id="org-analyst", name="Analyst Org"),
        ]
    )
    db.add_all(
        [
            User(
                id="user-admin",
                email="admin@example.com",
                org_id="org-admin",
                role="admin",
                password_hash="hash-admin",
            ),
            User(
                id="user-analyst",
                email="analyst@example.com",
                org_id="org-admin",
                role="analyst",
                password_hash="hash-analyst",
            ),
            User(
                id="user-viewer",
                email="viewer@example.com",
                org_id="org-analyst",
                role="viewer",
                password_hash="hash-viewer",
            ),
        ]
    )
    db.add_all(
        [
            ApiKey(
                id="key-1",
                key_hash="hash-key-1",
                label="primary",
                org_id="org-admin",
            ),
            ApiKey(
                id="key-2",
                key_hash="hash-key-2",
                label="secondary",
                org_id="org-analyst",
            ),
        ]
    )
    db.add_all(
        [
            McpServerRegistry(
                server_id="server-trusted",
                name="Trusted Server",
                risk_tier="TRUSTED_GENERAL",
            ),
            McpServerRegistry(
                server_id="server-caution",
                name="Caution Server",
                risk_tier="CAUTION_LIMITED",
            ),
            McpServerRegistry(
                server_id="server-high-risk",
                name="High Risk Server",
                risk_tier="HIGH_RISK_ISOLATED",
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/orgs/rollup")
    def org_rollup(session=Depends(get_session)):
        return get_org_rollup(session)

    that_app.dependency_overrides[get_session] = lambda: db
    response = TestClient(that_app).get("/api/orgs/rollup")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_orgs"] == 2
    assert payload["total_users"] == 3
    assert payload["total_api_keys"] == 2
    admin_rollup = next(
        item for item in payload["orgs"] if item["org_id"] == "org-admin"
    )
    assert admin_rollup["user_count"] == 2
    assert admin_rollup["role_breakdown"] == {"admin": 1, "analyst": 1}
    assert admin_rollup["api_key_count"] == 1
    assert admin_rollup["servers_by_tier"] == {
        "CAUTION_LIMITED": 1,
        "HIGH_RISK_ISOLATED": 1,
        "TRUSTED_GENERAL": 1,
    }
    print("PASS")