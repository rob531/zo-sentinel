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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    param_counts = [0, 1, 3, 12, 2]
    try:
        for index, count in enumerate(param_counts, start=1):
            session.add(
                McpToolListSnapshot(
                    server_id=f"srv{index}",
                    tool_name=f"tool_{index}",
                    param_names=[f"param_{param_index}" for param_index in range(count)],
                    annotations={},
                    observed_at=datetime.now(timezone.utc),
                    read_date=date.today(),
                )
            )
        session.commit()
    finally:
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
    response = client.get("/api/tool-snapshots/param-count-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_tools"] == 5, body
    assert body["tools_without_params"] == 1, body

    bands = {entry["band"]: entry["count"] for entry in body["param_bands"]}
    assert bands["0"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)