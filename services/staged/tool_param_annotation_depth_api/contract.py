"""Acceptance self-test for the tool parameter annotation depth API."""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                observed_at=datetime.now(timezone.utc),
                read_date=date.today(),
                server_id="srv-annotated",
                tool_name="search",
                param_names=["query", "limit"],
                annotations={"description": "Search indexed resources"},
            ),
            McpToolListSnapshot(
                id=2,
                observed_at=datetime.now(timezone.utc),
                read_date=date.today(),
                server_id="srv-annotated",
                tool_name="fetch",
                param_names=["url"],
                annotations={"description": "Fetch a resource"},
            ),
            McpToolListSnapshot(
                id=3,
                observed_at=datetime.now(timezone.utc),
                read_date=date.today(),
                server_id="srv-unannotated",
                tool_name="ping",
                param_names=[],
                annotations={},
            ),
        ]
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

    response = TestClient(app).get("/api/tools/param-annotation-depth")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["totals"]["servers"] == 2, body
    assert body["totals"]["tools"] == 3, body

    servers = {item["server_id"]: item for item in body["servers"]}
    assert servers["srv-annotated"]["annotated_share"] == 1.0, body
    assert servers["srv-unannotated"]["annotated_share"] == 0.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)