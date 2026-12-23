"""router.py -- thin HTTP surface for ask_corpus_duplicate_content_ratio.

Exposes `router` (mounted under /api/ask-corpus). Delegates to the
service's logic module while injecting a real DB session via Depends.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session, Base
from .logic import duplicate_content_ratio

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class TopHash(BaseModel):
    content_hash: str
    rows: int
    servers: int


class DuplicateContentRatioResponse(BaseModel):
    duplicate_groups: int
    duplicate_servers: int
    duplicate_rows: int
    total_rows: int
    duplicate_ratio: float = Field(..., ge=0.0, le=1.0)
    top_hashes: list[TopHash]


@router.get(
    "/duplicate-content",
    response_model=DuplicateContentRatioResponse,
    name="ask_corpus_duplicate_content_ratio",
)
def get_duplicate_content_ratio(
    db: Session = Depends(get_session),
) -> DuplicateContentRatioResponse:
    """Return statistics about duplicate content in the ask‑corpus index."""
    result = duplicate_content_ratio(db)
    return DuplicateContentRatioResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import AskCorpusDoc

    # ------------------------------------------------------------------- #
    # Build an in‑memory SQLite DB that mimics the real app DB
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    # Dependency override that yields a fresh session per request
    def get_test_session() -> Session:  # pragma: no cover
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------- #
    # Seed the ask_corpus_index table (AskCorpusDoc) with 5 rows:
    #   - hash "hash_a" appears 2 times
    #   - hash "hash_b" appears 3 times
    #   - each row has a distinct server_id
    # ------------------------------------------------------------------- #
    now = datetime.datetime.utcnow()
    seeds = [
        AskCorpusDoc(
            server_id=1,
            content_hash="hash_a",
            snippet="snippet 1",
            terms="term1",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id=2,
            content_hash="hash_a",
            snippet="snippet 2",
            terms="term2",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id=3,
            content_hash="hash_b",
            snippet="snippet 3",
            terms="term3",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id=4,
            content_hash="hash_b",
            snippet="snippet 4",
            terms="term4",
            indexed_at=now,
        ),
        AskCorpusDoc(
            server_id=5,
            content_hash="hash_b",
            snippet="snippet 5",
            terms="term5",
            indexed_at=now,
        ),
    ]

    with SessionLocal() as db:
        db.add_all(seeds)
        db.commit()

    # ------------------------------------------------------------------- #
    # Assemble FastAPI app with the router and the test DB override
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute request and validate contract
    # ------------------------------------------------------------------- #
    resp = client.get("/api/ask-corpus/duplicate-content")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()

    assert data["total_rows"] == 5, "total_rows mismatch"
    assert data["duplicate_groups"] == 2, "duplicate_groups mismatch"
    assert data["duplicate_rows"] == 5, "duplicate_rows mismatch"
    ratio = data["duplicate_ratio"]
    assert 0.0 <= ratio <= 1.0, "duplicate_ratio out of bounds"
    assert data["top_hashes"][0]["rows"] == 3, "top_hashes ordering mismatch"

    print("PASS")