"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Delegates to logic.py, injecting the real
SQLAlchemy Session via Depends(get_session). The module works both in the
staged and active service directories because intra‑service imports are
relative.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

# The logic function that performs the actual DB query and aggregation.
# It must return a mapping compatible with the response model defined below.
from .logic import snippet_length_distribution

router = APIRouter(prefix="/api/corpus", tags=["corpus"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class TermsPerDoc(BaseModel):
    min: int
    max: int
    avg: float


class SnippetLengthDistributionResponse(BaseModel):
    total_docs: int
    snippet_word_buckets: list[BucketCount]
    terms_per_doc: TermsPerDoc


@router.get(
    "/snippet-length-distribution",
    response_model=SnippetLengthDistributionResponse,
)
def get_distribution(
    server_id: int | None = None, db: Session = Depends(get_session)
) -> SnippetLengthDistributionResponse:
    """Return a histogram of snippet word‑length buckets and terms‑per‑doc stats."""
    data = snippet_length_distribution(db, server_id)
    return SnippetLengthDistributionResponse(**data)


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker, Session as SASession
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session as app_get_session
    from app.models import AskCorpusDoc

    # ------------------------------------------------------------------- #
    # Build an in‑memory SQLite app with the same models as the real app.
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_session() -> SASession:
        """Yield a fresh DB session bound to the in‑memory SQLite engine."""
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Create tables
    Base.metadata.create_all(bind=engine)

    # Seed four documents with known snippet lengths and term‑array sizes.
    docs = [
        {
            "server_id": 1,
            "content_hash": "h1",
            "indexed_at": datetime.datetime.utcnow(),
            "snippet": "word",
            "terms": ["t1"],
        },
        {
            "server_id": 2,
            "content_hash": "h2",
            "indexed_at": datetime.datetime.utcnow(),
            "snippet": "word " * 3,
            "terms": ["t1", "t2"],
        },
        {
            "server_id": 3,
            "content_hash": "h3",
            "indexed_at": datetime.datetime.utcnow(),
            "snippet": "word " * 25,
            "terms": ["t1", "t2", "t3", "t4", "t5"],
        },
        {
            "server_id": 4,
            "content_hash": "h4",
            "indexed_at": datetime.datetime.utcnow(),
            "snippet": "word " * 200,
            "terms": ["t" + str(i) for i in range(10)],
        },
    ]

    with TestSessionLocal() as sess:
        for d in docs:
            sess.add(
                AskCorpusDoc(
                    server_id=d["server_id"],
                    content_hash=d["content_hash"],
                    indexed_at=d["indexed_at"],
                    snippet=d["snippet"].strip(),
                    terms=d["terms"],
                )
            )
        sess.commit()

    # ------------------------------------------------------------------- #
    # Build FastAPI app, mount the router, and override the DB dependency.
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[app_get_session] = override_get_session

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute the request and validate the contract.
    # ------------------------------------------------------------------- #
    resp = client.get("/api/corpus/snippet-length-distribution")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    payload = resp.json()

    # Total docs
    assert payload["total_docs"] == 4, "total_docs mismatch"

    # Bucket counts sum to total docs
    bucket_counts = sum(b["count"] for b in payload["snippet_word_buckets"])
    assert bucket_counts == 4, "bucket counts do not sum to total docs"

    # Verify the '21-100' bucket count is exactly 1 (the 25‑word doc)
    bucket_21_100 = next(
        (b for b in payload["snippet_word_buckets"] if b["bucket"] == "21-100"), None
    )
    assert bucket_21_100 is not None, "'21-100' bucket missing"
    assert bucket_21_100["count"] == 1, "'21-100' bucket count incorrect"

    # Terms‑per‑doc stats
    terms_stats = payload["terms_per_doc"]
    assert terms_stats["max"] == 10, "max terms per doc incorrect"
    assert terms_stats["min"] == 1, "min terms per doc incorrect"
    # avg is a float; allow small rounding differences
    expected_avg = (1 + 2 + 5 + 10) / 4
    assert abs(terms_stats["avg"] - expected_avg) < 1e-6, "avg terms per doc incorrect"

    print("PASS")