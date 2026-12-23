from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    now = datetime.now(timezone.utc)
    session.add(
        AskCorpusDoc(
            server_id="srv1",
            snippet="alpha beta gamma delta epsilon",
            terms=["alpha", "beta", "gamma", "delta", "epsilon"],
            content_hash="hash-shared",
            indexed_at=now,
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv2",
            snippet="alpha beta gamma",
            terms=["alpha", "beta", "gamma"],
            content_hash="hash-shared",
            indexed_at=now,
        )
    )
    session.add(
        AskCorpusDoc(
            server_id="srv3",
            snippet="",
            terms=[],
            content_hash="hash-unique",
            indexed_at=now,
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
    response = client.get("/api/ask/corpus-snippet-shape")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_docs"] == 3, body
    assert body["distinct_servers"] in (2, 3), body

    duplicate_hashes = body["duplicate_hashes"]
    assert len(duplicate_hashes) == 1, body
    assert duplicate_hashes[0]["occurrences"] == 2, body

    term_counts = body["term_counts"]
    assert any(entry["term_count"] == 5 for entry in term_counts), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)