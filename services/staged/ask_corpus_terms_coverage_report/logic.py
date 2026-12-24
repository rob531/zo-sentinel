"""logic.py -- terms coverage statistics for the ask corpus."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _decode_terms(raw_terms: Any) -> Optional[List[Any]]:
    """Return the decoded terms list, or None for a null value."""
    if raw_terms is None:
        return None
    if isinstance(raw_terms, str):
        try:
            raw_terms = json.loads(raw_terms)
        except (TypeError, ValueError):
            return []
    if raw_terms is None:
        return None
    if isinstance(raw_terms, (list, tuple)):
        return list(raw_terms)
    return []


def _normalise_terms(raw_terms: Any) -> Optional[List[str]]:
    """Drop blank terms and lowercase the remaining terms."""
    decoded = _decode_terms(raw_terms)
    if decoded is None:
        return None
    return [
        term.strip().lower()
        for term in decoded
        if isinstance(term, str) and term.strip()
    ]


def build_terms_coverage_report(db: Session) -> Dict[str, Any]:
    """Compute term-list coverage statistics over the real corpus index."""
    rows = db.execute(select(AskCorpusDoc.terms)).all()

    term_counts: List[int] = []
    document_terms: List[set[str]] = []
    docs_with_null_terms = 0
    docs_with_empty_terms = 0
    docs_with_single_term = 0

    for (raw_terms,) in rows:
        terms = _normalise_terms(raw_terms)
        if terms is None:
            docs_with_null_terms += 1
            continue

        term_counts.append(len(terms))
        unique_terms = set(terms)
        document_terms.append(unique_terms)

        if not unique_terms:
            docs_with_empty_terms += 1
        elif len(unique_terms) == 1:
            docs_with_single_term += 1

    frequencies: Counter[str] = Counter()
    for terms in document_terms:
        frequencies.update(terms)

    if term_counts:
        minimum = int(min(term_counts))
        maximum = int(max(term_counts))
        median = statistics.median(term_counts)
        mean = float(sum(term_counts) / len(term_counts))
    else:
        minimum = 0
        maximum = 0
        median = 0
        mean = 0.0

    top_terms = [
        {"term": term, "doc_count": int(count)}
        for term, count in sorted(
            frequencies.items(), key=lambda item: (-item[1], item[0])
        )[:30]
    ]

    return {
        "docs_total": len(rows),
        "docs_with_empty_terms": docs_with_empty_terms,
        "docs_with_null_terms": docs_with_null_terms,
        "docs_with_single_term": docs_with_single_term,
        "term_count": {
            "min": minimum,
            "median": median,
            "max": maximum,
            "mean": mean,
        },
        "distinct_terms": len(frequencies),
        "top_terms": top_terms,
    }


def compute_terms_coverage_report(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the terms coverage computation."""
    return build_terms_coverage_report(db)


def get_terms_coverage_report(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the terms coverage computation."""
    return build_terms_coverage_report(db)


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
    AskCorpusDoc.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine)

    db = TestingSession()
    db.add_all(
        [
            AskCorpusDoc(
                server_id="server-1",
                snippet="first document",
                terms=["Python", "FastAPI", "SQLAlchemy"],
                content_hash="hash-1",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-2",
                snippet="second document",
                terms=["python"],
                content_hash="hash-2",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-3",
                snippet="third document",
                terms=[],
                content_hash="hash-3",
                indexed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/ask-corpus/terms-coverage")
    def terms_coverage(session: Session = Depends(get_session)):
        return build_terms_coverage_report(session)

    response = TestClient(local_app).get("/api/ask-corpus/terms-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["docs_total"] == 3
    assert payload["docs_with_empty_terms"] == 1
    assert payload["top_terms"][0]["doc_count"] == 2
    print("PASS")