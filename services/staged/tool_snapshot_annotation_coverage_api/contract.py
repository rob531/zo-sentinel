"""Acceptance self-test for the tool snapshot annotation coverage API."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    observed_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="contract-server-1",
                read_date=observed_at,
                tool_name="tool_one",
                title="Tool One",
                description="First tool",
                param_names=["argument"],
                annotations={"audience": ["user"]},
                tool_sha256="sha256-one",
                source="contract-seeded-source",
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                server_id="contract-server-2",
                read_date=observed_at,
                tool_name="tool_two",
                title=None,
                description="Second tool",
                param_names=["value"],
                annotations={"readOnlyHint": True},
                tool_sha256="sha256-two",
                source="other-source",
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                server_id="contract-server-3",
                read_date=observed_at,
                tool_name="tool_three",
                title="Tool Three",
                description="Third tool",
                param_names=[],
                annotations={},
                tool_sha256="sha256-three",
                source="contract-seeded-source",
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                server_id="contract-server-4",
                read_date=observed_at,
                tool_name="tool_four",
                title="Tool Four",
                description="Fourth tool",
                param_names=["query"],
                annotations=None,
                tool_sha256="sha256-four",
                source="other-source",
                observed_at=observed_at,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/tool-snapshots/annotation-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_tools"] == 4, body
    assert body["annotated"] == 2, body
    assert body["with_title"] == 3, body
    assert body["no_params"] == 1, body
    assert body["distinct_servers"] == 4, body
    assert any(
        item["source"] == "contract-seeded-source" and item["tool_count"] == 2
        for item in body["sources"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)