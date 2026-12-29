"""Acceptance self-test for the unauth access source-band API."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(eng, checkfirst=True)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    source_counts = {"source-a": 1, "source-b": 2, "source-c": 5}
    server_number = 1
    for source, count in source_counts.items():
        for _ in range(count):
            s.add(
                McpUnauthAccess(
                    server_id=f"srv{server_number}",
                    source=source,
                    unauth_access=True,
                    url=f"https://example.test/{server_number}",
                )
            )
            server_number += 1
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/unauth-access/source-band")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 8, body
    assert any(band["source_count"] >= 1 for band in body["bands"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)