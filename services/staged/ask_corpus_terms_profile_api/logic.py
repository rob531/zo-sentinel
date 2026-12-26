"""Logic for corpus term extraction and document-frequency aggregation."""
from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


class TermsProfile(List[Dict[str, Any]]):
    """Top terms plus the total number of distinct terms across all documents."""

    def __init__(self, entries: Iterable[Dict[str, Any]], total_terms: int):
        super().__init__(entries)
        self.total_terms = total_terms

    @property
    def terms(self) -> List[Dict[str, Any]]:
        return list(self)

    def __getitem__(self, key: Any) -> Any:
        if key == "terms":
            return list(self)
        if key == "total_terms":
            return self.total_terms
        return super().__getitem__(key)

    def keys(self) -> tuple[str, str]:
        return ("terms", "total_terms")

    def items(self) -> tuple[tuple[str, Any], ...]:
        return (("terms", list(self)), ("total_terms", self.total_terms))

    def as_dict(self) -> Dict[str, Any]:
        return {"terms": list(self), "total_terms": self.total_terms}


def _extract_terms(value: Any) -> List[str]:
    if value is None:
        return []

    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return [value]
        if isinstance(decoded, str):
            return [decoded]
        return _extract_terms(decoded)

    if isinstance(value, (list, tuple, set)):
        terms: List[str] = []
        for item in value:
            terms.extend(_extract_terms(item))
        return terms

    if isinstance(value, dict):
        terms = []
        for item in value.values():
            terms.extend(_extract_terms(item))
        return terms

    return [str(value)]


def get_corpus_terms(
    db: Session,
    limit: int = 50,
    *,
    n: Optional[int] = None,
    top_n: Optional[int] = None,
) -> TermsProfile:
    """Return the most common corpus terms and each term's document count."""
    if n is not None:
        limit = n
    if top_n is not None:
        limit = top_n

    rows = db.execute(select(AskCorpusDoc.terms)).all()
    counts: Counter[str] = Counter()

    for (raw_terms,) in rows:
        document_terms = {
            term
            for term in _extract_terms(raw_terms)
            if isinstance(term, str) and term
        }
        counts.update(document_terms)

    total_terms = len(counts)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    effective_limit = max(0, int(limit))
    entries = [
        {"term": term, "doc_count": int(doc_count)}
        for term, doc_count in ordered[:effective_limit]
    ]
    return TermsProfile(entries, total_terms)


get_terms_profile = get_corpus_terms
get_corpus_terms_profile = get_corpus_terms
ask_corpus_terms_profile = get_corpus_terms
list_corpus_terms = get_corpus_terms


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    class TermCount(BaseModel):
        term: str
        doc_count: int

    class TermsProfileResponse(BaseModel):
        terms: list[TermCount]
        total_terms: int

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    snippet="first",
                    terms=["shared", "alpha"],
                    content_hash="hash-a",
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    snippet="second",
                    terms=["shared", "beta"],
                    content_hash="hash-b",
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    snippet="third",
                    terms=["gamma"],
                    content_hash="hash-c",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/ask-corpus/terms", response_model=TermsProfileResponse)
    def terms_profile(limit: int = 50, db: Session = Depends(get_session)):
        profile = get_corpus_terms(db, limit)
        return TermsProfileResponse(
            terms=list(profile),
            total_terms=profile.total_terms,
        )

    with TestClient(that_app) as client:
        response = client.get("/api/ask-corpus/terms")
        assert response.status_code == 200
        payload = response.json()
        shared = next(
            item for item in payload["terms"] if item["term"] == "shared"
        )
        assert shared["doc_count"] == 2
        assert payload["total_terms"] >= 2

    print("PASS")