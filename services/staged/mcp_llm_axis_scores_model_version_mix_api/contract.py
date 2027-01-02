"""Acceptance self-test for the staged MCP LLM axis model-version mix API."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    from . import logic as service_logic
    from .router import router

    valid_axes = None
    for name in ("VALID_AXES", "VALID_AXIS_NAMES", "AXIS_NAMES"):
        candidate = getattr(service_logic, name, None)
        if candidate is not None:
            valid_axes = frozenset(candidate)
            break

    if valid_axes is None:
        valid_axes = frozenset(
            {
                "capability",
                "autonomy",
                "data_access",
                "privilege_escalation",
                "externality",
                "persistence",
                "observability",
            }
        )

    assert len(valid_axes) == 7, valid_axes
    axis_names = sorted(valid_axes)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    session = testing_session()
    session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name=axis_names[0],
                model_version="model-alpha",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-1",
                axis_name=axis_names[1],
                model_version="model-alpha",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-2",
                axis_name=axis_names[2],
                model_version="model-alpha",
            ),
            McpLlmAxisScore(
                id=4,
                server_id="server-2",
                axis_name=axis_names[3],
                model_version="model-beta",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/axis/model-version-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_model_versions"] == 2, body
    assert len(body["model_versions"]) == 2, body

    versions = {item["model_version"]: item for item in body["model_versions"]}
    assert "model-alpha" in versions, body
    assert versions["model-alpha"]["row_count"] == 3, body
    assert versions["model-alpha"]["server_count"] == 2, body

    for item in body["model_versions"]:
        assert item["axes"], body
        assert set(item["axes"]) <= valid_axes, body
        assert item["axis_count"] == len(set(item["axes"])), body
        assert item["row_count"] > 0, body
        assert item["server_count"] > 0, body
        assert item["first_scored_at"], body
        assert item["last_scored_at"], body
        datetime.fromisoformat(item["first_scored_at"].replace("Z", "+00:00"))
        datetime.fromisoformat(item["last_scored_at"].replace("Z", "+00:00"))

    datetime.fromisoformat(body["generated_at"].replace("Z", "+00:00"))
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)