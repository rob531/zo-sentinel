"""Logic for the read-only ask-corpus terms rollup service."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _normalise_terms(value: Any) -> List[str]:
    """Return the normalised, document-unique terms represented by a JSON value."""
    if isinstance(value, list):
        candidates: Iterable[Any] = value
    elif isinstance(value, dict):
        candidates = value.keys()
    else:
        return []

    terms: Set[str] = set()
    for candidate in candidates:
        if isinstance(candidate, str):
            term = candidate.strip().lower()
        elif isinstance(candidate, dict):
            raw = candidate.get("term")
            if not isinstance(raw, str):
                raw = candidate.get("name")
            term = raw.strip().lower() if isinstance(raw, str) else ""
        else:
            term = ""

        if term:
            terms.add(term[:120])

    return list(terms)


def corpus_terms_rollup(db: Session) -> Dict[str, Any]:
    """Compute document counts and corpus statistics over the real corpus index."""
    rows = db.execute(
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.terms,
            AskCorpusDoc.content_hash,
        )
    ).all()

    corpus_doc_count = len(rows)
    servers: Set[str] = set()
    hash_servers: Dict[str, Set[str]] = defaultdict(set)
    term_doc_counts: Counter[str] = Counter()

    for server_id, terms_value, content_hash in rows:
        if server_id is not None:
            servers.add(str(server_id))
        if content_hash is not None:
            hash_servers[str(content_hash)].add(
                str(server_id) if server_id is not None else ""
            )

        document_terms = _normalise_terms(terms_value)
        term_doc_counts.update(set(document_terms))

    duplicate_hash_groups = sum(
        1 for server_ids in hash_servers.values() if len(server_ids) > 1
    )

    ordered_terms = sorted(
        (
            {"term": term, "doc_count": int(doc_count)}
            for term, doc_count in term_doc_counts.items()
        ),
        key=lambda item: (-item["doc_count"], item["term"]),
    )[:100]

    return {
        "corpus_doc_count": corpus_doc_count,
        "distinct_server_count": len(servers),
        "duplicate_hash_groups": duplicate_hash_groups,
        "terms": ordered_terms,
    }


# Keep the public computation name discoverable for the service router.
ask_corpus_terms_rollup = corpus_terms_rollup
terms_rollup = corpus_terms_rollup
get_terms_rollup = corpus_terms_rollup


if __name__ == "__main__":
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    snippet="alpha",
                    terms=["Python", "FastAPI"],
                    content_hash="hash-a",
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    snippet="beta",
                    terms=["python", "sqlalchemy"],
                    content_hash="hash-b",
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    snippet="gamma",
                    terms=["Python", "testing"],
                    content_hash="hash-a",
                ),
                AskCorpusDoc(
                    server_id="server-d",
                    snippet="delta",
                    terms=["FastAPI"],
                    content_hash="hash-d",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/rollup")
    def rollup(db: Session = Depends(get_session)):
        return corpus_terms_rollup(db)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/rollup")
    assert response.status_code == 200
    payload = response.json()
    assert payload["corpus_doc_count"] == 4
    assert payload["duplicate_hash_groups"] >= 1
    assert payload["terms"]
    assert all(
        payload["terms"][index]["doc_count"] >= payload["terms"][index + 1]["doc_count"]
        for index in range(len(payload["terms"]) - 1)
    )
    assert all(term["term"] == term["term"].lower() for term in payload["terms"])
    print("PASS")