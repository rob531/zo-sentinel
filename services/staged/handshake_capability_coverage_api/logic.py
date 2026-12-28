"""logic.py -- handshake capability coverage data and computation layer."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


router = APIRouter(prefix="/api")


def _capability_keys(value: Any) -> Set[str]:
    """Return the top-level keys from a capabilities JSON value."""
    if value is None:
        return set()

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return set()

    if not isinstance(value, dict):
        return set()

    return {str(key) for key in value.keys()}


def capability_coverage(db: Session) -> Dict[str, Any]:
    """Compute capability coverage for each server in handshake readings."""
    rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.capabilities,
            McpHandshakeReading.www_auth,
            McpHandshakeReading.instructions,
            McpHandshakeReading.tool_count,
        ).order_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.observed_at,
        )
    ).all()

    coverage: Dict[str, Dict[str, Any]] = {}

    for server_id, capabilities, www_auth, instructions, tool_count in rows:
        server_key = str(server_id)
        entry = coverage.setdefault(
            server_key,
            {
                "capabilities": set(),
                "has_www_auth": False,
                "has_instructions": False,
                "tool_count": 0,
            },
        )

        entry["capabilities"].update(_capability_keys(capabilities))
        entry["has_www_auth"] = entry["has_www_auth"] or bool(
            www_auth and str(www_auth).strip()
        )
        entry["has_instructions"] = entry["has_instructions"] or bool(
            instructions and str(instructions).strip()
        )
        if tool_count is not None:
            entry["tool_count"] = int(tool_count)

    servers: List[Dict[str, Any]] = []
    for server_id in sorted(coverage):
        entry = coverage[server_id]
        capabilities = sorted(entry["capabilities"])
        servers.append(
            {
                "server_id": server_id,
                "capability_count": len(capabilities),
                "capabilities": capabilities,
                "has_www_auth": entry["has_www_auth"],
                "has_instructions": entry["has_instructions"],
                "tool_count": entry["tool_count"],
            }
        )

    return {
        "servers": servers,
        "totals": {
            "servers": len(servers),
            "servers_with_any_capability": sum(
                1 for server in servers if server["capability_count"] > 0
            ),
            "servers_without_capabilities": sum(
                1 for server in servers if server["capability_count"] == 0
            ),
        },
    }


get_capability_coverage = capability_coverage


@router.get("/handshake/capability-coverage")
def capability_coverage_endpoint(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return capability_coverage(db)


def _self_test() -> None:
    """Exercise the endpoint with two real ORM rows in an in-memory SQLite DB."""
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="server-a",
                read_date=now,
                capabilities={"tools": [], "prompts": []},
                www_auth="",
                instructions=None,
                tool_count=2,
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-b",
                read_date=now,
                capabilities={},
                www_auth="Bearer token",
                instructions=None,
                tool_count=0,
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/capability-coverage")
        assert response.status_code == 200
        payload = response.json()

    assert payload["servers"][0]["server_id"] == "server-a"
    assert payload["servers"][0]["capability_count"] == 2
    assert payload["servers"][0]["capabilities"] == ["prompts", "tools"]
    assert payload["servers"][1]["server_id"] == "server-b"
    assert payload["servers"][1]["capability_count"] == 0
    assert payload["servers"][1]["has_www_auth"] is True
    assert payload["totals"] == {
        "servers": 2,
        "servers_with_any_capability": 1,
        "servers_without_capabilities": 1,
    }

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()