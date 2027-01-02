"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

import json
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def top_terms(db: Session, limit: int = 50) -> Dict[str, object]:
    """Return the most common terms in the corpus and their document counts."""
    rows = db.execute(select(AskCorpusDoc.terms)).all()
    term_documents: Dict[str, int] = {}

    for (raw_terms,) in rows:
        if raw_terms is None:
            continue

        try:
            parsed_terms = (
                json.loads(raw_terms)
                if isinstance(raw_terms, (str, bytes, bytearray))
                else raw_terms
            )
        except (TypeError, ValueError):
            continue

        if not isinstance(parsed_terms, list):
            continue

        for term in set(
            term for term in parsed_terms if isinstance(term, str)
        ):
            term_documents[term] = term_documents.get(term, 0) + 1

    safe_limit = max(0, min(int(limit), 200))
    ordered_terms = sorted(
        term_documents.items(),
        key=lambda item: (-item[1], item[0]),
    )

    return {
        "documents": len(rows),
        "distinct_terms": len(term_documents),
        "terms": [
            {"term": term, "documents": documents}
            for term, documents in ordered_terms[:safe_limit]
        ],
    }


get_top_terms = top_terms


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
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                AskCorpusDoc(server_id="one", terms=["shared", "alpha"]),
                AskCorpusDoc(server_id="two", terms=["shared", "beta"]),
                AskCorpusDoc(server_id="three", terms=["shared", "gamma"]),
                AskCorpusDoc(server_id="four", terms=["delta"]),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/ask-corpus/top-terms")
    def endpoint(
        limit: int = 50,
        db: Session = Depends(get_session),
    ):
        return top_terms(db, limit)

    with TestClient(that_app) as client:
        response = client.get("/api/ask-corpus/top-terms")
        assert response.status_code == 200
        payload = response.json()
        assert payload["documents"] == 4
        shared = next(
            item for item in payload["terms"] if item["term"] == "shared"
        )
        assert shared["documents"] == 3
        limited = client.get("/api/ask-corpus/top-terms?limit=2")
        assert limited.status_code == 200
        assert len(limited.json()["terms"]) <= 2

    print("PASS")