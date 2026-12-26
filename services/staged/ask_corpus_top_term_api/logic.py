"""Logic layer for the ask-corpus top-terms service."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def top_terms(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return the most frequent normalised terms in the ask corpus."""
    try:
        bounded_limit = max(1, min(200, int(limit)))
    except (TypeError, ValueError):
        bounded_limit = 25

    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()

    counts: Dict[str, int] = {}
    for _server_id, raw_terms in rows:
        row_terms = set()
        for raw_term in raw_terms or []:
            if not isinstance(raw_term, str):
                continue
            term = raw_term.strip().lower()
            if term:
                row_terms.add(term)
        for term in row_terms:
            counts[term] = counts.get(term, 0) + 1

    ordered_terms: List[Dict[str, Any]] = [
        {"term": term, "doc_count": count}
        for term, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "documents": len(rows),
        "distinct_terms": len(counts),
        "terms": ordered_terms[:bounded_limit],
    }


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    db.add_all(
        [
            AskCorpusDoc(server_id="server-1", terms=[" MCP ", "alpha"]),
            AskCorpusDoc(server_id="server-2", terms=["mcp", " beta "]),
            AskCorpusDoc(server_id="server-3", terms=["gamma"]),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/ask/top-terms")
    def _endpoint(limit: int = 25, session: Session = Depends(get_session)):
        return top_terms(session, limit)

    that_app.dependency_overrides[get_session] = lambda: db
    with TestClient(that_app) as client:
        response = client.get("/api/ask/top-terms?limit=25")

    assert response.status_code == 200
    payload = response.json()
    assert payload["documents"] == 3
    assert payload["distinct_terms"] == 4
    assert payload["terms"][0]["term"] == "mcp"
    assert payload["terms"][0]["doc_count"] == 2

    db.close()
    print("PASS")


if __name__ == "__main__":
    _self_test()