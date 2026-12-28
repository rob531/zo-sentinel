"""HTTP surface for the ask-corpus snippet length profile API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

try:
    from .logic import ask_corpus_snippet_length_profile as _profile
except ImportError:
    try:
        from .logic import corpus_length_profile as _profile
    except ImportError:
        from .logic import snippet_length_profile as _profile

router = APIRouter(
    prefix="/api/profile",
    tags=["ask-corpus-snippet-length-profile"],
)


class CorpusSnippetLengthProfileResponse(BaseModel):
    total: int
    length_buckets: dict[str, int]
    avg_terms_per_doc: float
    empty_terms_docs: int
    median_snippet_chars: int
    indexed_last_7d: int


@router.get(
    "/ask-corpus-snippets",
    response_model=CorpusSnippetLengthProfileResponse,
)
def get_corpus_snippet_length_profile(
    db: Session = Depends(get_session),
) -> CorpusSnippetLengthProfileResponse:
    return _profile(db)


if __name__ == "__main__":
    from datetime import datetime, timedelta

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
    session = SessionLocal()

    now = datetime.utcnow()
    session.add_all(
        [
            AskCorpusDoc(
                server_id="server-1",
                snippet="a" * 100,
                terms=["alpha", "beta"],
                content_hash="hash-1",
                indexed_at=now - timedelta(days=1),
            ),
            AskCorpusDoc(
                server_id="server-2",
                snippet="b" * 500,
                terms=[],
                content_hash="hash-2",
                indexed_at=now - timedelta(days=2),
            ),
            AskCorpusDoc(
                server_id="server-3",
                snippet="c" * 1500,
                terms=["gamma", "delta", "epsilon"],
                content_hash="hash-3",
                indexed_at=now - timedelta(days=3),
            ),
            AskCorpusDoc(
                server_id="server-4",
                snippet="d" * 3000,
                terms=["zeta"],
                content_hash="hash-4",
                indexed_at=now - timedelta(days=8),
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    response = TestClient(test_app).get("/api/profile/ask-corpus-snippets")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 4, payload
    assert payload["length_buckets"] == {
        "0-200": 1,
        "201-800": 1,
        "801-2000": 1,
        "2001+": 1,
    }, payload
    assert payload["empty_terms_docs"] == 1, payload
    assert payload["median_snippet_chars"] == 1000, payload
    assert payload["indexed_last_7d"] == 3, payload
    print("PASS")