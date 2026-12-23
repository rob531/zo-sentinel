"""logic.py -- the service's data/computation layer (one concern, one file).

Computes term frequency statistics from the real application corpus index.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def top_terms(db: Session, n: int = 20) -> Dict[str, Any]:
    """Return the most frequent corpus terms and their distinct server counts."""
    limit = max(0, int(n))
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()

    occurrences: Counter[str] = Counter()
    servers_by_term: defaultdict[str, set[Any]] = defaultdict(set)

    for server_id, terms in rows:
        if not isinstance(terms, (list, tuple)):
            continue
        for term in terms:
            if isinstance(term, dict):
                term = term.get("term")
            if term is None:
                continue
            term = str(term)
            occurrences[term] += 1
            servers_by_term[term].add(server_id)

    ordered = sorted(
        occurrences,
        key=lambda term: (-occurrences[term], term),
    )[:limit]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n": limit,
        "total_terms": len(occurrences),
        "terms": [
            {
                "term": term,
                "occurrences": int(occurrences[term]),
                "server_count": int(len(servers_by_term[term])),
            }
            for term in ordered
        ],
    }


def get_top_terms(db: Session, n: int = 20) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the conventional name."""
    return top_terms(db, n)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/ask/corpus/terms/top")
    def corpus_terms_top(n: int = 20, db: Session = Depends(get_session)):
        return top_terms(db, n)

    with TestSession() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-1",
                    snippet="first document",
                    terms=["alpha", "shared"],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    snippet="second document",
                    terms=["alpha", "beta"],
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    snippet="third document",
                    terms=["alpha", "shared"],
                    content_hash="hash-3",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/ask/corpus/terms/top?n=2")
    assert response.status_code == 200
    payload = response.json()
    assert payload["terms"][0]["term"] == "alpha"
    assert payload["terms"][0]["server_count"] >= 1
    print("PASS")