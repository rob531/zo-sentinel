"""Acceptance self-test for the tool annotation-key coverage service."""
from __future__ import annotations

import sys
from datetime import date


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                tool_name="search",
                annotations={"destructiveHint": False, "readOnlyHint": True},
                param_names=["query", "limit"],
                read_date=date(2025, 1, 1),
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                tool_name="fetch",
                annotations={"readOnlyHint": True},
                param_names=["query"],
                read_date=date(2025, 1, 1),
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv2",
                tool_name="mutate",
                annotations=None,
                param_names=["filter"],
                read_date=date(2025, 1, 2),
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv2",
                tool_name="status",
                annotations={},
                param_names=None,
                read_date=date(2025, 1, 2),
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

    response = TestClient(app).get("/api/tools/annotation-key-coverage")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["with_annotations"] == 2, body
    assert body["without_annotations"] == 2, body
    assert body["annotation_keys"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)