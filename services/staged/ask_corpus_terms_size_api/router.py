"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the pure‑logic function in .logic.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import profile_corpus

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class BucketItem(BaseModel):
    bucket: str
    servers: int


class TopTermItem(BaseModel):
    term: str
    documents: int


class ProfileResponse(BaseModel):
    servers: int
    total_terms: int
    distinct_terms: int
    buckets: List[BucketItem]
    top_terms: List[TopTermItem]
    generated_at: datetime = Field(..., alias="generated_at")


@router.get("/terms-size", response_model=ProfileResponse)
def get_terms_size(db: Session = Depends(get_session)) -> ProfileResponse:
    rows = [
        {"server_id": row.server_id, "terms": row.terms}
        for row in db.execute(select(AskCorpusDoc)).scalars()
    ]
    profile = profile_corpus(rows)
    return ProfileResponse(**profile)


# --------------------------------------------------------------------------- #
# Self‑test when run as a script
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build a temporary in‑memory SQLite DB with the real models
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app.models import Base  # noqa: E402

    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed three AskCorpusDoc rows
    test_db = TestSession()
    now = datetime.utcnow()
    test_db.add_all(
        [
            AskCorpusDoc(
                server_id=1,
                content_hash="hash1",
                indexed_at=now,
                snippet="snippet 1",
                terms=None,
            ),
            AskCorpusDoc(
                server_id=2,
                content_hash="hash2",
                indexed_at=now,
                snippet="snippet 2",
                terms=["alpha", "beta", "gamma"],
            ),
            AskCorpusDoc(
                server_id=3,
                content_hash="hash3",
                indexed_at=now,
                snippet="snippet 3",
                terms=[
                    "t1",
                    "t2",
                    "t3",
                    "t4",
                    "t5",
                    "t6",
                    "t7",
                    "t8",
                    "t9",
                    "t10",
                    "t11",
                    "t12",
                ],
            ),
        ]
    )
    test_db.commit()

    # Override the dependency to use the test session
    async def get_test_session() -> Session:  # type: ignore[override]
        try:
            yield test_db
        finally:
            pass

    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session
    app.include_router(router)

    client = TestClient(app)

    resp = client.get("/api/ask-corpus/terms-size")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    try:
        assert data["servers"] == 3
        assert data["distinct_terms"] >= 1
        bucket_sum = sum(b["servers"] for b in data["buckets"])
        assert bucket_sum == 3
    except AssertionError:
        print("FAIL: response content did not meet expectations", file=sys.stderr)
        sys.exit(1)

    print("PASS")