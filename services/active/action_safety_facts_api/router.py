"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_action_safety_facts

router = APIRouter(prefix="/api/action-safety", tags=["action-safety"])


@router.get("/{server_id}")
def get_action_safety(
    server_id: str,
    db: Session = Depends(get_session),
    read_date: str | None = None,
) -> dict:
    """Per-tool retry-safety and undo-tool facts for one server.

    Path/query values are passed to logic as plain strings; validation of
    `read_date` lives in logic. Absence of evidence is reported as UNKNOWN.
    """
    return get_action_safety_facts(db, server_id=server_id, read_date=read_date)


if __name__ == "__main__":
    import json
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpHandshakeReading, McpToolListSnapshot

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    session = SessionLocal()

    session.add(
        McpToolListSnapshot(
            server_id="srv-alpha",
            read_date="2026-12-17",
            tool_name="search_docs",
            title=None,
            description="Search the documentation corpus.",
            param_names=["q", "limit"],
            annotations={"readOnlyHint": True, "idempotentHint": True},
            tool_sha256="a" * 64,
            source="mcpsec_alpha",
            observed_at=datetime(2026, 12, 17, 12, 0, 0),
        )
    )
    session.add(
        McpToolListSnapshot(
            server_id="srv-alpha",
            read_date="2026-12-23",
            tool_name="list_users",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="b" * 64,
            source="a2ui_beta",
            observed_at=datetime(2026, 12, 23, 12, 0, 0),
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-alpha",
            read_date="2026-12-17",
            init_status=200,
            tools_status=401,
            protocol_version=None,
            server_name=None,
            server_version=None,
            instructions=None,
            capabilities={},
            www_auth=None,
            tool_count=2,
            tools_sha256="c" * 64,
            source="mcpsec_alpha",
            observed_at=datetime(2026, 12, 17, 12, 0, 0),
        )
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(test_app)

    known = client.get("/api/action-safety/srv-alpha")
    assert known.status_code == 200, known.text
    known_body = known.json()
    assert isinstance(known_body, dict), known_body
    known_text = json.dumps(known_body).upper()
    assert "SEARCH_DOCS" in known_text, known_body
    assert "LIST_USERS" in known_text, known_body

    unknown = client.get("/api/action-safety/srv-absent")
    assert unknown.status_code == 200, unknown.text
    unknown_body = unknown.json()
    assert isinstance(unknown_body, dict), unknown_body
    assert "UNKNOWN" in json.dumps(unknown_body).upper(), unknown_body

    session.close()
    engine.dispose()
    print("PASS")