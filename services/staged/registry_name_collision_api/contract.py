"""contract.py -- acceptance self‑test for the registry_name_collision_api service.

Running this module as a script starts a FastAPI app with an in‑memory SQLite
database, seeds it with test data, overrides the real DB session dependency,
calls the service endpoint and asserts the expected response shape.

Exit code 0 prints ``PASS``; any exception prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    """Boot the service, seed test data, invoke the endpoint and validate."""
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy test engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer (must be used, not re‑implemented)
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # Service router under test
    from .router import router

    # ------------------------------------------------------------------ #
    # 1️⃣  Create an in‑memory SQLite engine and initialise the schema.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    # Session factory bound to the test engine
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # 2️⃣  Seed the required rows.
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # Two servers with the same name (case‑insensitive) but different tiers
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="GitHub MCP",
            risk_tier="HIGH",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="GitHub MCP",
            risk_tier="LOW",
        )
    )
    # A uniquely‑named server that must not appear in the collision groups
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Unique Server",
            risk_tier="MEDIUM",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # 3️⃣  Dependency override: provide a fresh session per request.
    # ------------------------------------------------------------------ #
    def _override() -> Generator[TestingSession, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # 4️⃣  Assemble the FastAPI app with the router and the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # 5️⃣  Exercise the endpoint and assert the contract.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/registry/name-collisions?limit=50&offset=0")
    assert response.status_code == 200, f"Unexpected status: {response.text}"
    body = response.json()

    # Expected shape checks
    assert body["total_groups"] == 1, f"total_groups mismatch: {body}"
    group = body["groups"][0]
    assert group["name_key"] == "github mcp", f"name_key mismatch: {group}"
    assert group["server_count"] == 2, f"server_count mismatch: {group}"
    assert group["distinct_tiers"] == 2, f"distinct_tiers mismatch: {group}"
    assert set(group["tiers"]) == {"HIGH", "LOW"}, f"tiers mismatch: {group}"
    assert len(group["members"]) == 2, f"members length mismatch: {group}"
    member_ids = {m["server_id"] for m in group["members"]}
    assert member_ids == {"srv1", "srv2"}, f"unexpected members: {member_ids}"

    # Ensure the unique server is not part of any group
    all_member_ids = {m["server_id"] for g in body["groups"] for m in g["members"]}
    assert "srv3" not in all_member_ids, "unique server incorrectly included"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)