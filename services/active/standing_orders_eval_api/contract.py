"""Acceptance self-test for the standing-orders evaluation API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="srv-known",
                read_date="2026-12-22",
                tool_name="detailed_tool",
                title=None,
                description="A detailed tool description.",
                param_names=["argument"],
                annotations={"hint": "present"},
                tool_sha256="detailed-tool-hash",
                source="mcpsec_contract",
            )
        )
        session.add(
            McpToolListSnapshot(
                id=2,
                server_id="srv-known",
                read_date="2026-12-28",
                tool_name="names_only_tool",
                title=None,
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256="names-only-tool-hash",
                source="a2ui_contract",
            )
        )
        session.add(
            McpHandshakeReading(
                id=1,
                server_id="srv-known",
                read_date="2026-12-28",
                init_status=200,
                tools_status=200,
                protocol_version=None,
                server_name=None,
                server_version=None,
                instructions=None,
                capabilities=None,
                www_auth=None,
                tool_count=2,
                tools_sha256=None,
                source="a2ui_contract",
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

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)

    response = client.post(
        "/api/standing-orders/evaluate?server_id=srv-known",
        json={"rules": {}},  # session repair 2026-12-30: rules is an object, not a list,
    )
    assert response.status_code == 200, response.text

    response = client.post(
        "/api/standing-orders/evaluate?server_id=srv-unknown",
        json={"rules": {}},  # session repair 2026-12-30: rules is an object, not a list,
    )
    assert response.status_code == 200, response.text
    assert "UNKNOWN" in response.text, response.text

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)