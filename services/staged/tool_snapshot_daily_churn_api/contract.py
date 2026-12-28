from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    today = date.today()
    previous = today - timedelta(days=1)

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-1",
            tool_name="alpha",
            tool_sha256="sha-alpha-old",
            read_date=previous,
            observed_at=datetime.combine(previous, datetime.min.time(), tzinfo=timezone.utc),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-1",
            tool_name="alpha",
            tool_sha256="sha-alpha-new",
            read_date=today,
            observed_at=datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv-2",
            tool_name="beta",
            tool_sha256="sha-beta-new",
            read_date=today,
            observed_at=datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc),
        )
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

    with TestClient(app) as client:
        response = client.get("/api/tool-snapshots/daily-churn?days=14")
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["days"] == 14, body
        assert len(body["series"]) == 2, body

        later = body["series"][-1]
        assert later["tool_rows"] == 2, body
        assert later["servers"] == 2, body
        assert later["distinct_sha"] == 2, body
        assert later["changed_tools"] == 1, body
        assert later["added_tools"] == 1, body
        assert body["totals"]["changed_tools"] == 1, body
        assert body["totals"]["servers_touched"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)