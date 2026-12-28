"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import duplicate_snippet_report

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class TopDuplicate(BaseModel):
    content_hash: str
    server_ids: list[str]
    count: int = Field(..., ge=1)


class DuplicateSnippetReportResponse(BaseModel):
    distinct_hashes: int
    duplicated_hashes: int
    duplicate_row_share: float
    top_duplicates: list[TopDuplicate]


@router.get(
    "/duplicate-snippets",
    response_model=DuplicateSnippetReportResponse,
    name="duplicate_snippet_report",
)
def get_duplicate_snippet_report(
    db: Session = Depends(get_session),
) -> DuplicateSnippetReportResponse:
    """Return a report on duplicated content hashes in the ask_corpus_index."""
    report = duplicate_snippet_report(db)
    return DuplicateSnippetReportResponse(**report)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from datetime import datetime
    from app.db import Base
    from app.models import AskCorpusDoc

    # In‑memory SQLite engine (static pool to allow multiple connections)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables
    Base.metadata.create_all(bind=engine)

    # Seed data
    session = SessionLocal()
    rows = [
        AskCorpusDoc(
            server_id="srv-1",
            snippet="snippet A",
            terms=[],
            content_hash="hash-dup",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="srv-2",
            snippet="snippet B",
            terms=[],
            content_hash="hash-dup",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="srv-3",
            snippet="snippet C",
            terms=[],
            content_hash="hash-unique-1",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="srv-4",
            snippet="snippet D",
            terms=[],
            content_hash="hash-unique-2",
            indexed_at=datetime.utcnow(),
        ),
    ]
    session.add_all(rows)
    session.commit()

    # Override the dependency to use the in‑memory session
    def get_test_session() -> Session:  # pragma: no cover
        return session

    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session
    app.include_router(router)

    client = TestClient(app)
    resp = client.get("/api/ask-corpus/duplicate-snippets")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()

    # Assertions per acceptance criteria
    assert data["duplicated_hashes"] == 1, "Expected exactly one duplicated hash"
    top = next(
        (item for item in data["top_duplicates"] if item["content_hash"] == "hash-dup"),
        None,
    )
    assert top is not None, "Duplicated hash not found in top_duplicates"
    assert set(top["server_ids"]) == {"srv-1", "srv-2"}, "Server IDs mismatch"
    print("PASS")