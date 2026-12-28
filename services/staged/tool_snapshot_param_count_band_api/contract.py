"""Acceptance self-test for the tool snapshot parameter-count band API."""

from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    snapshot_at = datetime(2025, 1, 1, 12, 0, 0)
    session = testing_session()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            tool_name="tool_zero",
            param_names=[],
            read_date=snapshot_at,
            observed_at=snapshot_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv1",
            tool_name="tool_one",
            param_names=["alpha"],
            read_date=snapshot_at,
            observed_at=snapshot_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv2",
            tool_name="tool_three",
            param_names=["alpha", "beta", "gamma"],
            read_date=snapshot_at,
            observed_at=snapshot_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=4,
            server_id="srv3",
            tool_name="tool_twelve",
            param_names=[f"param_{index}" for index in range(12)],
            read_date=snapshot_at,
            observed_at=snapshot_at,
        )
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

    client = TestClient(app)
    response = client.get("/api/tools/param-count-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["bands"], body
    assert body["total_tools"] == 4, body
    assert body["total_servers"] == 3, body

    band_counts = {band["band"]: band["tool_count"] for band in body["bands"]}
    assert band_counts["0"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)