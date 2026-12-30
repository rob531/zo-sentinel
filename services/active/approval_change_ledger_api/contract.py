"""Acceptance self-test for the approval change ledger API."""
from __future__ import annotations

import hashlib
import sys
from datetime import datetime  # session repair 2026-12-30: SQLite DateTime needs datetime objects


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpHandshakeReading, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="srv-contract",
                read_date="2026-12-22",
                tool_name="alpha",
                title=None,
                description="Detailed alpha description.",
                param_names=["query"],
                annotations={"hint": "Use query."},
                tool_sha256=hashlib.sha256(b"alpha-detailed").hexdigest(),
                source="mcpsec_contract",
                observed_at=datetime(2026, 12, 22),
            )
        )
        session.add(
            McpToolListSnapshot(
                id=2,
                server_id="srv-contract",
                read_date="2026-12-28",
                tool_name="alpha",
                title=None,
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256=hashlib.sha256(b"alpha").hexdigest(),
                source="a2ui_contract",
                observed_at=datetime(2026, 12, 28),
            )
        )
        session.add(
            McpHandshakeReading(
                id=1,
                server_id="srv-contract",
                read_date="2026-12-28",
                init_status=200,
                tools_status=200,
                protocol_version="2025-03-26",
                server_name="Contract server",
                server_version="1.0",
                instructions=None,
                capabilities={},
                www_auth=None,
                tool_count=1,
                tools_sha256=hashlib.sha256(b"alpha").hexdigest(),
                source="a2ui_contract",
                observed_at=datetime(2026, 12, 28),
            )
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_session

    client = TestClient(application)

    seeded = client.get("/api/changes/srv-contract")
    assert seeded.status_code == 200, seeded.text
    seeded_body = seeded.json()
    assert isinstance(seeded_body, dict), seeded_body

    unknown = client.get("/api/changes/server-with-no-snapshots")
    assert unknown.status_code == 200, unknown.text
    unknown_body = unknown.json()
    assert isinstance(unknown_body, dict), unknown_body

    def contains_unknown(value: object) -> bool:
        if isinstance(value, str):
            return value.upper() == "UNKNOWN"
        if isinstance(value, dict):
            return any(contains_unknown(item) for item in value.values())
        if isinstance(value, list):
            return any(contains_unknown(item) for item in value)
        return False

    assert contains_unknown(unknown_body), unknown_body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)