"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import compute_terms_cardinality

router = APIRouter(prefix="/api/ask/corpus", tags=["ask_corpus_terms_cardinality_rollup"])


class BandCount(BaseModel):
    band: str
    count: int


class TopTerm(BaseModel):
    term: str
    docs: int


class TermsCardinalityResponse(BaseModel):
    terms_count_bands: List[BandCount]
    total_docs: int
    distinct_terms: int
    top_terms: List[TopTerm]


@router.get("/terms-cardinality", response_model=TermsCardinalityResponse)
def get_terms_cardinality(db: Session = Depends(get_session)) -> TermsCardinalityResponse:
    rows = [
        {
            "server_id": doc.server_id,
            "snippet": doc.snippet,
            "terms": doc.terms,
            "content_hash": doc.content_hash,
            "indexed_at": doc.indexed_at,
        }
        for doc in db.execute(select(AskCorpusDoc)).scalars().all()
    ]
    result = compute_terms_cardinality(rows)
    # Pydantic model expects list of dicts for nested structures
    result["terms_count_bands"] = [
        {"band": b["band"], "count": b["count"]} for b in result.get("terms_count_bands", [])
    ]
    result["top_terms"] = [
        {"term": t["term"], "docs": t["docs"]} for t in result.get("top_terms", [])
    ]
    return TermsCardinalityResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build an in‑memory SQLite DB mirroring the real schema
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import Base from the app's db module (it holds the metadata)
    from app.db import Base  # noqa: E402

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed test data
    sess = SessionLocal()
    now = datetime.utcnow()
    test_rows = [
        # terms length 0
        AskCorpusDoc(
            server_id=1,
            content_hash="hash1",
            indexed_at=now,
            snippet="",
            terms=[],
        ),
        # terms length 1
        AskCorpusDoc(
            server_id=2,
            content_hash="hash2",
            indexed_at=now,
            snippet="",
            terms=["alpha"],
        ),
        # terms length 2
        AskCorpusDoc(
            server_id=3,
            content_hash="hash3",
            indexed_at=now,
            snippet="",
            terms=["alpha", "beta"],
        ),
        # terms length 4
        AskCorpusDoc(
            server_id=4,
            content_hash="hash4",
            indexed_at=now,
            snippet="",
            terms=["a", "b", "c", "d"],
        ),
        # terms length 9
        AskCorpusDoc(
            server_id=5,
            content_hash="hash5",
            indexed_at=now,
            snippet="",
            terms=[f"t{i}" for i in range(9)],
        ),
    ]
    sess.add_all(test_rows)
    sess.commit()

    # Override the get_session dependency
    def get_test_session() -> Session:
        return sess

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    resp = client.get("/api/ask/corpus/terms-cardinality")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    try:
        assert data["total_docs"] == 5
        # Find band counts
        band_map = {b["band"]: b["count"] for b in data["terms_count_bands"]}
        assert band_map.get("0", 0) == 1
        assert band_map.get("8+", 0) == 1
        assert isinstance(data["top_terms"], list) and len(data["top_terms"]) > 0
    except AssertionError:
        print("FAIL: response content did not meet expectations", file=sys.stderr)
        sys.exit(1)

    print("PASS")