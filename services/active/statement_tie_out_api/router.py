"""HTTP surface for statement tie-out analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    McpHandshakeReading,
    McpLlmAxisScore,
    McpRegistryEvent,
    McpScoreDispute,
    McpServerRegistry,
    McpToolListSnapshot,
)

from .logic import get_statement_tie_out

router = APIRouter(prefix="/api/tie-out", tags=["statement-tie-out"])


@router.get("/{server_id}")
def get_tie_out(
    server_id: str,
    db: Session = Depends(get_session),
) -> dict[str, object]:
    return get_statement_tie_out(db, server_id=server_id)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for model in (
        McpToolListSnapshot,
        McpHandshakeReading,
        McpRegistryEvent,
        McpServerRegistry,
        McpLlmAxisScore,
        McpScoreDispute,
    ):
        model.__table__.create(test_engine, checkfirst=True)

    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_session = TestSession()

    test_session.add(
        McpToolListSnapshot(
            server_id="self-test-server",
            read_date="2026-12-17",
            tool_name="example_tool",
            title="Example tool",
            description="An example tool used by the router self-test.",
            tool_sha256="a" * 64,
            source="self-test",
        )
    )
    test_session.add(
        McpHandshakeReading(
            server_id="self-test-server",
            read_date="2026-12-17",
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-06-18",
            server_name="self-test-server",
            server_version="1.0.0",
            tool_count=1,
            tools_sha256="a" * 64,
            source="self-test",
        )
    )
    test_session.add(
        McpRegistryEvent(
            registry_name="self-test-registry",
            version="1.0.0",
            server_id="self-test-server",
            source="self-test",
        )
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield test_session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/tie-out/self-test-server")
        assert response.status_code == 200, response.text
        assert isinstance(response.json(), dict)

    test_session.close()
    test_engine.dispose()
    print("PASS")