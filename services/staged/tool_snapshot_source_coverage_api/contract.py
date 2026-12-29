"""Acceptance self-test for the tool snapshot source coverage API."""
from __future__ import annotations

import sys
from datetime import date, datetime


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
                server_id="server-1",
                read_date=date(2024, 1, 1),
                tool_name="shared-tool",
                title="Shared Tool",
                description="Shared tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-1",
                source="registry",
                observed_at=datetime(2024, 1, 1, 1, 0, 0),
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-2",
                read_date=date(2024, 1, 1),
                tool_name="beta-tool",
                title="Beta Tool",
                description="Beta tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-2",
                source="registry",
                observed_at=datetime(2024, 1, 2, 1, 0, 0),
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-3",
                read_date=date(2024, 1, 1),
                tool_name="gamma-tool",
                title="Gamma Tool",
                description="Gamma tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-3",
                source="registry",
                observed_at=datetime(2024, 1, 3, 1, 0, 0),
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-1",
                read_date=date(2024, 1, 1),
                tool_name="delta-tool",
                title="Delta Tool",
                description="Delta tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-4",
                source="registry",
                observed_at=datetime(2024, 1, 4, 1, 0, 0),
            ),
            McpToolListSnapshot(
                id=5,
                server_id="server-4",
                read_date=date(2024, 1, 1),
                tool_name="shared-tool",
                title="Shared Tool",
                description="Shared tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-5",
                source="mesh",
                observed_at=datetime(2024, 1, 5, 1, 0, 0),
            ),
            McpToolListSnapshot(
                id=6,
                server_id="server-5",
                read_date=date(2024, 1, 1),
                tool_name="zeta-tool",
                title="Zeta Tool",
                description="Zeta tool description",
                param_names="[]",
                annotations="{}",
                tool_sha256="sha256-6",
                source="mesh",
                observed_at=datetime(2024, 1, 6, 1, 0, 0),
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
    response = client.get("/api/tools/snapshots/source-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_sources"] == 2, body
    assert body["total_rows"] == 6, body

    sources = body["sources"]
    registry = next(row for row in sources if row["source"] == "registry")
    assert registry["servers"] == 3, body
    assert registry["tools"] == 4, body

    for row in sources:
        datetime.fromisoformat(row["first_observed_at"])
        datetime.fromisoformat(row["last_observed_at"])

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)