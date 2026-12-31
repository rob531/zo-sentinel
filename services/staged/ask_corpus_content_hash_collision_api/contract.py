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
    from app.models import AskCorpusDoc

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        AskCorpusDoc(
            server_id="srv-shared-a",
            content_hash="shared-hash",
            indexed_at=datetime(2025, 1, 1),
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv-shared-b",
            content_hash="shared-hash",
            indexed_at=datetime(2025, 1, 2),
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv-unique",
            content_hash="unique-hash",
            indexed_at=datetime(2025, 1, 3),
        )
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

    with TestClient(app) as client:
        response = client.get("/api/ask-corpus/hash-collisions")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_docs"] == 3, body
    assert body["distinct_hashes"] == 2, body
    assert body["duplicate_hash_count"] == 1, body
    assert body["duplicated_server_count"] == 2, body
    assert any(
        duplicate["content_hash"] == "shared-hash"
        and duplicate["count"] == 2
        and set(duplicate["server_ids"]) == {"srv-shared-a", "srv-shared-b"}
        for duplicate in body["top_duplicates"]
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