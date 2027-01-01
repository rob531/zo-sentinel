"""Data and computation layer for the ask-corpus term-shape endpoint."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from json import loads
from typing import Any, Dict, Iterable, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


_BUCKETS = ("0", "1-3", "4-7", "8-15", "16+")


def _flatten_terms(value: Any) -> Iterable[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("[") or stripped.startswith("{"):
            try:
                return list(_flatten_terms(loads(value)))
            except (TypeError, ValueError):
                return [value]
        return [value]
    if isinstance(value, Mapping):
        terms: list[str] = []
        for item in value.values():
            terms.extend(_flatten_terms(item))
        return terms
    if isinstance(value, (list, tuple, set)):
        terms = []
        for item in value:
            terms.extend(_flatten_terms(item))
        return terms
    return [str(value)]


def _bucket_for(length: int) -> str:
    if length == 0:
        return "0"
    if length <= 3:
        return "1-3"
    if length <= 7:
        return "4-7"
    if length <= 15:
        return "8-15"
    return "16+"


def term_shape(db: Session) -> Dict[str, Any]:
    """Return term and document statistics for the indexed ask corpus."""
    rows = db.execute(
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.snippet,
            AskCorpusDoc.terms,
            AskCorpusDoc.content_hash,
            AskCorpusDoc.indexed_at,
        )
    ).all()

    bucket_counts = Counter({bucket: 0 for bucket in _BUCKETS})
    term_counts: Counter[str] = Counter()
    snippet_lengths: list[int] = []
    hash_counts: Counter[str] = Counter()
    servers: set[Any] = set()

    for server_id, snippet, terms, content_hash, _indexed_at in rows:
        if server_id is not None:
            servers.add(server_id)

        snippet_lengths.append(len(snippet or ""))

        if content_hash is not None:
            hash_counts[content_hash] += 1

        for term in _flatten_terms(terms):
            term_counts[term] += 1
            bucket_counts[_bucket_for(len(term))] += 1

    docs = len(rows)
    if snippet_lengths:
        average = sum(snippet_lengths) / len(snippet_lengths)
    else:
        average = 0.0

    return {
        "docs": docs,
        "term_length_buckets": [
            {"bucket": bucket, "count": int(bucket_counts[bucket])}
            for bucket in _BUCKETS
        ],
        "top_terms": [
            {"term": term, "count": int(count)}
            for term, count in sorted(
                term_counts.items(), key=lambda item: (-item[1], item[0])
            )[:20]
        ],
        "snippet_length": {
            "min": min(snippet_lengths) if snippet_lengths else 0,
            "max": max(snippet_lengths) if snippet_lengths else 0,
            "avg": float(average),
        },
        "duplicate_content_hashes": sum(
            1 for count in hash_counts.values() if count > 1
        ),
        "distinct_servers": len(servers),
    }


get_term_shape = term_shape
term_length_summary = term_shape
build_term_shape = term_shape


def _self_test() -> None:
    from fastapi import Depends, FastAPI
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

    with SessionLocal() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    snippet="abc",
                    terms=["x", "long-term"],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    snippet="hello",
                    terms=["a", "b", "c"],
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    snippet="hi",
                    terms=["tool"],
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/ask-corpus/term-shape")
    def read_term_shape(db: Session = Depends(get_session)):
        return term_shape(db)

    with TestClient(test_app) as client:
        response = client.get("/api/ask-corpus/term-shape")
        assert response.status_code == 200
        payload = response.json()

    assert payload["docs"] == 3
    assert payload["duplicate_content_hashes"] == 1
    assert sum(item["count"] for item in payload["term_length_buckets"]) == sum(
        len(doc.terms) for doc in [
            AskCorpusDoc(server_id="server-a", terms=["x", "long-term"]),
            AskCorpusDoc(server_id="server-b", terms=["a", "b", "c"]),
            AskCorpusDoc(server_id="server-c", terms=["tool"]),
        ]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()