"""Acceptance self-test for the ask_corpus_term_top_n service."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="srv1",
                    snippet="first document",
                    terms=["alpha", "beta", "gamma"],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="srv2",
                    snippet="second document",
                    terms=["alpha", "beta"],
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="srv3",
                    snippet="third document",
                    terms=["alpha"],
                    content_hash="hash-3",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    route_paths = [getattr(route, "path", "") for route in router.routes]
    if any(path.startswith("/api/") for path in route_paths):
        app.include_router(router)
    else:
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/ask/corpus/terms/top", params={"n": 2})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["n"] == 2, body
    assert body["total_terms"] == 3, body
    assert body["terms"], body
    assert body["terms"][0]["term"] == "alpha", body
    assert body["terms"][0]["occurrences"] == 3, body
    assert "server_count" in body["terms"][0], body
    assert body["terms"][0]["server_count"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)