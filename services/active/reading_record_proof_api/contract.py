"""Acceptance self-test for the reading_record_proof_api service."""
from __future__ import annotations

import sys
from datetime import datetime
from typing import Any


def _find_value(value: Any, names: set[str]) -> Any:
    if isinstance(value, dict):
        for name in names:
            if name in value:
                return value[name]
        for child in value.values():
            found = _find_value(child, names)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_value(child, names)
            if found is not None:
                return found
    return None


def _contains_unknown(value: Any) -> bool:
    if isinstance(value, str):
        return "UNKNOWN" in value.upper()
    if isinstance(value, dict):
        return any(_contains_unknown(child) for child in value.values())
    if isinstance(value, list):
        return any(_contains_unknown(child) for child in value)
    return False


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-proof",
            read_date="2026-12-17",
            tool_name="read_record",
            title="Read record",
            description="Return a dated reading.",
            param_names="server_id,date",
            annotations="read_only",
            tool_sha256="a" * 64,
            source="self-test",
            observed_at=datetime(2026, 12, 17, 12, 0, 0),
        )
    )
    session.commit()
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
    response = client.get("/api/record/srv-proof/2026-12-17")
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict), body

    assert _find_value(body, {"server_id", "server"}) == "srv-proof", body
    assert str(_find_value(body, {"read_date", "date"})) == "2026-12-17", body

    canonical = _find_value(body, {"canonical_line", "canonical"})
    record_hash = _find_value(body, {"record_hash", "sha256", "hash"})
    position = _find_value(body, {"position", "chain_position", "index"})
    assert canonical is not None and str(canonical).strip(), body
    assert record_hash is not None and str(record_hash).strip(), body
    assert position is not None, body

    missing = client.get("/api/record/srv-missing/2026-12-17")
    assert missing.status_code in (200, 404), missing.text
    missing_body = missing.json()
    assert _contains_unknown(missing_body), missing_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)