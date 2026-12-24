"""Query and aggregate indexed terms from the real ask corpus."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

MAX_SAMPLED_ROWS = 5000
router = APIRouter()


class TermCount(BaseModel):
    term: str
    doc_count: int


class TopTermsResponse(BaseModel):
    terms: List[TermCount]
    total_terms: int
    total_docs: int
    sampled_docs: int


def _decode_terms(value: Any) -> List[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []

    if not isinstance(value, list):
        return []

    return [term for term in value if isinstance(term, str) and term]


def compute_top_terms(
    db: Session,
    limit: int = 25,
    min_doc_count: int = 1,
) -> TopTermsResponse:
    """Count corpus terms in Python and return the most frequent terms."""
    limit = max(1, min(200, limit))

    total_docs = int(
        db.execute(
            select(func.count(func.distinct(AskCorpusDoc.content_hash)))
        ).scalar_one()
    )

    rows = db.execute(
        select(AskCorpusDoc.terms, AskCorpusDoc.content_hash)
        .distinct()
        .order_by(AskCorpusDoc.content_hash)
        .limit(MAX_SAMPLED_ROWS)
    ).all()

    counts: Counter[str] = Counter()
    seen_hashes = set()
    sampled_docs = 0

    for terms_value, content_hash in rows:
        if content_hash is not None:
            if content_hash in seen_hashes:
                continue
            seen_hashes.add(content_hash)

        sampled_docs += 1
        for term in set(_decode_terms(terms_value)):
            counts[term] += 1

    eligible = [
        (term, count)
        for term, count in counts.items()
        if count >= min_doc_count
    ]
    eligible.sort(key=lambda item: (-item[1], item[0]))

    return TopTermsResponse(
        terms=[
            TermCount(term=term, doc_count=count)
            for term, count in eligible[:limit]
        ],
        total_terms=len(eligible),
        total_docs=total_docs,
        sampled_docs=sampled_docs,
    )


@router.get("/ask-corpus/top-terms", response_model=TopTermsResponse)
def get_top_terms(
    limit: int = Query(default=25),
    min_doc_count: int = Query(default=1),
    db: Session = Depends(get_session),
) -> TopTermsResponse:
    return compute_top_terms(
        db,
        limit=max(1, min(200, limit)),
        min_doc_count=min_doc_count,
    )


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                    server_id="server-1",
                    snippet="first",
                    terms=["mcp", "auth"],
                ),
                AskCorpusDoc(
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                    server_id="server-2",
                    snippet="second",
                    terms=["mcp"],
                ),
                AskCorpusDoc(
                    content_hash="hash-3",
                    indexed_at=datetime.now(timezone.utc),
                    server_id="server-3",
                    snippet="third",
                    terms=["auth", "oauth"],
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")

    def override_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask-corpus/top-terms")
        assert response.status_code == 200, response.text
        payload = response.json()
        counts: Dict[str, int] = {
            item["term"]: item["doc_count"] for item in payload["terms"]
        }
        assert payload["total_docs"] == 3, payload
        assert counts["mcp"] == 2, payload
        assert counts["oauth"] == 1, payload

    print("PASS")