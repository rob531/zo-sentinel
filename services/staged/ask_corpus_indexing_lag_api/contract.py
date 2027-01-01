from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            AskCorpusDoc(
                server_id="fresh-server",
                snippet="Fresh document",
                terms="fresh",
                content_hash="hash-fresh",
                indexed_at=now - timedelta(hours=1),
            ),
            AskCorpusDoc(
                server_id="stale-server",
                snippet="Stale document",
                terms="stale",
                content_hash="hash-stale",
                indexed_at=now - timedelta(days=2),
            ),
            AskCorpusDoc(
                server_id="very-stale-server",
                snippet="Very stale document",
                terms="very stale",
                content_hash="hash-very-stale",
                indexed_at=now - timedelta(days=10),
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

    client = TestClient(app)
    response = client.get("/api/ask-corpus/indexing-lag")
    assert response.status_code == 200, response.text

    body = response.json()
    expected_bands = {"fresh": 1, "stale": 1, "very_stale": 1}
    allowed_bands = set(expected_bands)

    assert body["count"] == 3, body
    assert body["lag_bands"] == expected_bands, body
    assert len(body["servers"]) == 3, body
    assert all(server["lag_band"] in allowed_bands for server in body["servers"]), body
    assert "as_of" in body, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)