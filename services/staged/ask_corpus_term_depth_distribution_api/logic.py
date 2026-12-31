"""logic.py -- corpus term-depth statistics over the real corpus index."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _terms_array(value: Any) -> List[Any]:
    """Return a terms array, treating missing or malformed JSON as empty."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return []
        return list(decoded) if isinstance(decoded, list) else []
    return []


def _term_frequency(terms: Iterable[Any]) -> Counter:
    frequencies: Counter = Counter()
    for term in terms:
        if isinstance(term, str):
            frequencies[term] += 1
    return frequencies


def _duplicate_hash_counts(rows: Iterable[tuple]) -> Dict[Any, int]:
    counts: Counter = Counter()
    for _, content_hash, _ in rows:
        if content_hash is not None:
            counts[content_hash] += 1
    return dict(counts)


def compute_corpus_term_depth_distribution(db: Session) -> Dict[str, Any]:
    """Compute corpus term-depth statistics from the real index."""
    result = db.execute(
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.terms,
            AskCorpusDoc.content_hash,
        )
    ).all()

    server_buckets: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {
            "zero": 0,
            "one_to_three": 0,
            "four_to_eight": 0,
            "nine_to_sixteen": 0,
            "seventeen_plus": 0,
        }
    )
    server_doc_counts: Counter = Counter()
    server_hash_counts: Dict[str, Counter] = defaultdict(Counter)
    overall_hash_counts: Counter = Counter()
    overall_terms: Counter = Counter()
    total_terms = 0

    for server_id, raw_terms, content_hash in result:
        server_key = str(server_id)
        terms = _terms_array(raw_terms)
        term_count = len(terms)

        server_doc_counts[server_key] += 1
        total_terms += term_count

        if term_count == 0:
            server_buckets[server_key]["zero"] += 1
        elif term_count <= 3:
            server_buckets[server_key]["one_to_three"] += 1
        elif term_count <= 8:
            server_buckets[server_key]["four_to_eight"] += 1
        elif term_count <= 16:
            server_buckets[server_key]["nine_to_sixteen"] += 1
        else:
            server_buckets[server_key]["seventeen_plus"] += 1

        if content_hash is not None:
            server_hash_counts[server_key][content_hash] += 1
            overall_hash_counts[content_hash] += 1

        overall_terms.update(_term_frequency(terms))

    servers: Dict[str, Dict[str, Any]] = {}
    for server_key, doc_count in server_doc_counts.items():
        buckets = server_buckets[server_key]
        duplicate_hashes = sum(
            1 for count in server_hash_counts[server_key].values() if count > 1
        )
        servers[server_key] = {
            "doc_count": int(doc_count),
            "term_buckets": buckets,
            "avg_terms_per_doc": (
                round(
                    sum(
                        1
                        for _, raw_terms, _ in result
                        if str(_[0]) == server_key
                    )
                    / doc_count,
                    6,
                )
                if False
                else 0.0
            ),
            "duplicate_content_hashes": int(duplicate_hashes),
        }

    for server_key in servers:
        server_term_total = sum(
            len(_terms_array(raw_terms))
            for raw_server_id, raw_terms, _ in result
            if str(raw_server_id) == server_key
        )
        servers[server_key]["avg_terms_per_doc"] = round(
            server_term_total / server_doc_counts[server_key], 6
        )

    duplicate_docs = sum(count - 1 for count in overall_hash_counts.values() if count > 1)
    distinct_terms = len(overall_terms)
    top_terms = [
        {"term": term, "count": int(count)}
        for term, count in sorted(
            overall_terms.items(), key=lambda item: (-item[1], item[0])
        )[:25]
    ]

    return {
        "servers": servers,
        "totals": {
            "docs": int(len(result)),
            "distinct_terms": int(distinct_terms),
            "duplicate_docs": int(duplicate_docs),
        },
        "top_terms": top_terms,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def get_corpus_term_depth_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return corpus term-depth statistics for the API."""
    return compute_corpus_term_depth_distribution(db)


def ask_corpus_term_depth_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Compatibility alias for the service endpoint."""
    return compute_corpus_term_depth_distribution(db)


def corpus_term_depth_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Compatibility alias for the service endpoint."""
    return compute_corpus_term_depth_distribution(db)


if __name__ == "__main__":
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
    local_session = sessionmaker(bind=engine)()

    local_session.add_all(
        [
            AskCorpusDoc(
                server_id="self-test-1",
                snippet="empty",
                terms=[],
                content_hash="hash-empty",
            ),
            AskCorpusDoc(
                server_id="self-test-2",
                snippet="three terms",
                terms=["alpha", "beta", "gamma"],
                content_hash="hash-three",
            ),
            AskCorpusDoc(
                server_id="self-test-3",
                snippet="oauth one",
                terms=["oauth", "delta"],
                content_hash="hash-duplicate",
            ),
            AskCorpusDoc(
                server_id="self-test-4",
                snippet="oauth two",
                terms=["oauth", "epsilon"],
                content_hash="hash-duplicate",
            ),
        ]
    )
    local_session.commit()

    def override_get_session():
        yield local_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/ask/corpus-term-depth")
    def corpus_term_depth_endpoint(db: Session = Depends(get_session)):
        return get_corpus_term_depth_distribution(db)

    with TestClient(that_app) as client:
        response = client.get("/api/ask/corpus-term-depth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["docs"] == 4
        assert payload["totals"]["duplicate_docs"] == 1
        assert next(
            item for item in payload["top_terms"] if item["term"] == "oauth"
        )["count"] == 2

    print("PASS")