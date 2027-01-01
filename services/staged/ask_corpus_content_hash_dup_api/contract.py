from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc, Base

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            AskCorpusDoc(
                server_id="srv1",
                content_hash="h1",
                indexed_at=now,
                snippet="private snippet one",
                terms=["one"],
            ),
            AskCorpusDoc(
                server_id="srv2",
                content_hash="h1",
                indexed_at=now,
                snippet="private snippet two",
                terms=["two"],
            ),
            AskCorpusDoc(
                server_id="srv3",
                content_hash="h2",
                indexed_at=now,
                snippet="private snippet three",
                terms=["three"],
            ),
            AskCorpusDoc(
                server_id="srv4",
                content_hash="h2",
                indexed_at=now,
                snippet="private snippet four",
                terms=["four"],
            ),
            AskCorpusDoc(
                server_id="srv5",
                content_hash="h3",
                indexed_at=now,
                snippet="private snippet five",
                terms=["five"],
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/ask/corpus-duplicate-hashes")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_docs"] == 5, body
    assert body["distinct_hashes"] == 3, body
    assert body["duplicate_hash_count"] == 2, body

    groups = {group["content_hash"]: group for group in body["duplicate_groups"]}
    assert "h1" in groups, body
    assert groups["h1"]["doc_count"] == 2, body
    assert groups["h1"]["server_ids"] == ["srv1", "srv2"], body
    assert groups["h1"]["server_count"] == 2, body
    assert "private snippet" not in response.text, response.text

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)