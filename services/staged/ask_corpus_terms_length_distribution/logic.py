"""Logic for the ask corpus terms-length distribution service."""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


_BUCKETS = ("0", "1", "2-3", "4-6", "7-10", "11+")
_MAX_TOP_SERVERS = 25


def _terms_length(terms: Any) -> int:
    """Return the length of a terms JSON array, treating missing data as empty."""
    value = terms
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return 0
    if isinstance(value, (list, tuple)):
        return len(value)
    return 0


def _bucket_for(length: int) -> str:
    if length == 0:
        return "0"
    if length == 1:
        return "1"
    if length <= 3:
        return "2-3"
    if length <= 6:
        return "4-6"
    if length <= 10:
        return "7-10"
    return "11+"


def ask_corpus_terms_length_distribution(db: Session) -> Dict[str, Any]:
    """Compute terms-length distribution and per-server totals from the corpus."""
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()

    bucket_counts = {bucket: 0 for bucket in _BUCKETS}
    server_terms: Dict[str, int] = defaultdict(int)
    total_terms = 0

    for server_id, terms in rows:
        length = _terms_length(terms)
        bucket_counts[_bucket_for(length)] += 1
        total_terms += length
        server_terms[str(server_id)] += length

    top_servers = [
        {"server_id": server_id, "terms_count": terms_count}
        for server_id, terms_count in sorted(
            server_terms.items(),
            key=lambda item: (-item[1], item[0]),
        )[:_MAX_TOP_SERVERS]
    ]

    total_docs = len(rows)
    return {
        "total_docs": total_docs,
        "unique_servers": len(server_terms),
        "mean_terms_per_doc": (total_terms / total_docs) if total_docs else 0.0,
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in _BUCKETS
        ],
        "top_servers": top_servers,
    }


def compute_terms_length_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility name for the terms-length computation."""
    return ask_corpus_terms_length_distribution(db)


def get_terms_length_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility name for the terms-length computation."""
    return ask_corpus_terms_length_distribution(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-0",
                    snippet="empty",
                    terms=[],
                    content_hash="hash-0",
                ),
                AskCorpusDoc(
                    server_id="server-1",
                    snippet="one",
                    terms=["a"],
                    content_hash="hash-1",
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    snippet="three",
                    terms=["a", "b", "c"],
                    content_hash="hash-3",
                ),
                AskCorpusDoc(
                    server_id="server-7",
                    snippet="seven",
                    terms=["a", "b", "c", "d", "e", "f", "g"],
                    content_hash="hash-7",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/ask/corpus/terms-length")
    def terms_length_endpoint(session=__import__("fastapi").Depends(get_session)):
        return ask_corpus_terms_length_distribution(session)

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/ask/corpus/terms-length")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_docs"] == 4
    assert sum(item["count"] for item in payload["buckets"]) == 4
    assert payload["top_servers"][0]["terms_count"] == 7
    print("PASS")