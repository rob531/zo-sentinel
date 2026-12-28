from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import AskCorpusDoc, Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        eng,
        tables=[McpServerRegistry.__table__, AskCorpusDoc.__table__],
    )
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpServerRegistry(
                server_id="srv-a1",
                name="Source A server 1",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="srv-a2",
                name="Source A server 2",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="srv-a3",
                name="Source A server 3",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="srv-b1",
                name="Source B server 1",
                registry_source="source-b",
            ),
            McpServerRegistry(
                server_id="srv-b2",
                name="Source B server 2",
                registry_source="source-b",
            ),
            McpServerRegistry(
                server_id="srv-b3",
                name="Source B server 3",
                registry_source="source-b",
            ),
        ]
    )
    s.add_all(
        [
            AskCorpusDoc(
                server_id="srv-a1",
                snippet="aa",
                terms=["one"],
                content_hash="hash-a1",
            ),
            AskCorpusDoc(
                server_id="srv-a2",
                snippet="aaaa",
                terms=["one", "two"],
                content_hash="hash-a2",
            ),
            AskCorpusDoc(
                server_id="srv-a3",
                snippet="aaaaaa",
                terms=["one", "two", "three"],
                content_hash="hash-a1",
            ),
            AskCorpusDoc(
                server_id="srv-b1",
                snippet="0123456789",
                terms=["one"],
                content_hash="hash-b1",
            ),
            AskCorpusDoc(
                server_id="srv-b2",
                snippet="01234567890123456789",
                terms=["one", "two"],
                content_hash="hash-b2",
            ),
            AskCorpusDoc(
                server_id="srv-b3",
                snippet="012345678901234567890123456789",
                terms=["one", "two", "three"],
                content_hash="hash-b3",
            ),
        ]
    )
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

    client = TestClient(app)
    response = client.get("/api/ask-corpus/snippet-length-profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["sources"]) == 2, body

    sources = {item["registry_source"]: item for item in body["sources"]}
    assert "source-a" in sources, body
    assert "source-b" in sources, body
    assert sources["source-a"]["docs"] == 3, body
    assert sources["source-b"]["docs"] == 3, body
    assert sources["source-a"]["snippet_len_median"] == 4, body
    assert sources["source-b"]["snippet_len_median"] == 20, body
    assert sources["source-a"]["duplicate_hashes"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)