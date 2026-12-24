"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.ask_corpus_index_age_cohort.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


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
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    newest = datetime.utcnow()
    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv-1", name="A", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv-2", name="B", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv-3", name="C", risk_tier="LOW"))
    s.add(McpServerRegistry(server_id="srv-4", name="D", risk_tier="MEDIUM"))
    s.add(
        AskCorpusDoc(
            server_id="srv-1",
            snippet="alpha",
            terms="alpha",
            content_hash="hash-a",
            indexed_at=newest,
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-2",
            snippet="beta",
            terms="beta",
            content_hash="hash-b",
            indexed_at=newest - timedelta(days=2),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-3",
            snippet="gamma",
            terms="gamma",
            content_hash="hash-b",
            indexed_at=newest - timedelta(days=10),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-4",
            snippet="delta",
            terms="delta",
            content_hash="hash-c",
            indexed_at=newest - timedelta(days=45),
        )
    )
    s.add(
        AskCorpusDoc(
            server_id="srv-orphan",
            snippet="epsilon",
            terms="epsilon",
            content_hash="hash-d",
            indexed_at=newest,
        )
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
    response = client.get("/api/ask-corpus/index-freshness")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 5, body
    assert body["distinct_servers"] == 5, body
    assert body["distinct_hashes"] == 4, body
    assert body["duplicate_hash_rows"] == 2, body
    assert body["orphan_rows"] == 1, body
    assert len(body["cohorts"]) == 4, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)