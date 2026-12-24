"""logic.py -- snippet-length and terms-size distribution over the corpus index."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc


_WORD_BUCKETS = ("0", "1-5", "6-20", "21-100", "100+")


def _word_count(snippet: Optional[str]) -> int:
    if not snippet:
        return 0
    return len(snippet.split())


def _terms_size(terms: Any) -> int:
    if isinstance(terms, (list, tuple)):
        return len(terms)
    return 0


def snippet_length_distribution(
    db: Session, server_id: Optional[str] = None
) -> Dict[str, Any]:
    """Compute snippet word-length and terms-per-document distributions."""
    statement = select(AskCorpusDoc.server_id, AskCorpusDoc.snippet, AskCorpusDoc.terms)
    if server_id is not None:
        statement = statement.where(AskCorpusDoc.server_id == server_id)

    rows = db.execute(statement).all()

    bucket_counts = {bucket: 0 for bucket in _WORD_BUCKETS}
    term_sizes: List[int] = []

    for _server_id, snippet, terms in rows:
        word_count = _word_count(snippet)
        if word_count == 0:
            bucket = "0"
        elif word_count <= 5:
            bucket = "1-5"
        elif word_count <= 20:
            bucket = "6-20"
        elif word_count <= 100:
            bucket = "21-100"
        else:
            bucket = "100+"
        bucket_counts[bucket] += 1
        term_sizes.append(_terms_size(terms))

    total_docs = len(rows)
    if term_sizes:
        terms_min = min(term_sizes)
        terms_max = max(term_sizes)
        terms_avg = float(sum(term_sizes) / len(term_sizes))
    else:
        terms_min = 0
        terms_max = 0
        terms_avg = 0.0

    return {
        "total_docs": total_docs,
        "snippet_word_buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]} for bucket in _WORD_BUCKETS
        ],
        "terms_per_doc": {
            "min": terms_min,
            "max": terms_max,
            "avg": terms_avg,
        },
    }


compute_snippet_length_distribution = snippet_length_distribution


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    test_session = SessionLocal()

    test_session.add_all(
        [
            AskCorpusDoc(
                server_id="seed-1",
                snippet="one",
                terms=["a"],
                content_hash="hash-1",
            ),
            AskCorpusDoc(
                server_id="seed-2",
                snippet="one two three",
                terms=["a", "b"],
                content_hash="hash-2",
            ),
            AskCorpusDoc(
                server_id="seed-3",
                snippet=" ".join(["word"] * 25),
                terms=["a", "b", "c", "d", "e"],
                content_hash="hash-3",
            ),
            AskCorpusDoc(
                server_id="seed-4",
                snippet=" ".join(["word"] * 200),
                terms=["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"],
                content_hash="hash-4",
            ),
        ]
    )
    test_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/corpus/snippet-length-distribution")
    def snippet_length_endpoint(
        server_id: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return snippet_length_distribution(db, server_id)

    def override_get_session() -> Session:
        return test_session

    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/corpus/snippet-length-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_docs"] == 4
        assert sum(item["count"] for item in payload["snippet_word_buckets"]) == 4
        buckets = {item["bucket"]: item["count"] for item in payload["snippet_word_buckets"]}
        assert buckets["21-100"] == 1
        assert payload["terms_per_doc"]["max"] == 10

    test_session.close()
    engine.dispose()
    print("PASS")