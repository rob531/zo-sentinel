"""Acceptance self-test for the protocol adoption API."""
from __future__ import annotations

import json
import sys
from datetime import date


def _has_associated_count(value: object, label: object, expected: int) -> bool:
    if isinstance(value, dict):
        if label in value and value[label] == expected:
            return True
        for key, item in value.items():
            if item == label and any(
                isinstance(candidate, int) and candidate == expected
                for candidate in value.values()
            ):
                return True
            if _has_associated_count(item, label, expected):
                return True
    elif isinstance(value, list):
        return any(_has_associated_count(item, label, expected) for item in value)
    return False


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpHandshakeReading(
                server_id="contract-known-1",
                read_date=date(2026, 12, 17),
                init_status="ready",
                tools_status="ready",
                protocol_version="proto-contract-2026-12",
                server_name="Contract Known One",
                capabilities={"cap-contract-alpha": {}},
                tool_count=2,
            ),
            McpHandshakeReading(
                server_id="contract-known-2",
                read_date=date(2026, 12, 17),
                init_status="ready",
                tools_status="ready",
                protocol_version="proto-contract-2026-12",
                server_name="Contract Known Two",
                capabilities={"cap-contract-alpha": {}},
                tool_count=None,
            ),
            McpHandshakeReading(
                server_id="contract-unknown",
                read_date=date(2026, 12, 17),
                init_status="unknown",
                tools_status="unknown",
                protocol_version="proto-contract-unknown",
                server_name="Contract Unknown",
                capabilities=None,
                tool_count=None,
            ),
        ]
    )
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="contract-known-1",
                read_date=date(2026, 12, 17),
                tool_name="contract-tool-one",
                title="Contract Tool One",
            ),
            McpToolListSnapshot(
                server_id="contract-known-2",
                read_date=date(2026, 12, 17),
                tool_name="contract-tool-two",
                title="Contract Tool Two",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    response = TestClient(app).get("/api/protocol-adoption")
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, (dict, list)), body

    encoded = json.dumps(body, default=str)
    assert "2026-12-17" in encoded, body
    assert "proto-contract-2026-12" in encoded, body
    assert "cap-contract-alpha" in encoded, body
    assert _has_associated_count(body, "proto-contract-2026-12", 2), body
    assert _has_associated_count(body, "cap-contract-alpha", 2), body
    assert "unknown" in encoded.lower(), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)