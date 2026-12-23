"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Delegates to the service's logic layer,
injecting the real DB session via Depends(get_session). Mirrors the
structure of services/_exemplar/router.py.
"""
from __future__ import annotations

from datetime import datetime
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import content_hash_collision_report

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class CollisionGroup(BaseModel):
    content_hash: str
    server_ids: list[int]
    server_count: int = Field(..., alias="server_count")


class CollisionReportResponse(BaseModel):
    total_rows: int
    collision_hash_count: int
    affected_server_count: int
    groups: list[CollisionGroup]


@router.get(
    "/content-hash-collisions",
    response_model=CollisionReportResponse,
    name="Ask Corpus Content‑Hash Collisions",
)
def get_content_hash_collisions(
    db: Session = Depends(get_session),
) -> CollisionReportResponse:
    """Return a report of content‑hash collisions across servers."""
    report = content_hash_collision_report(db)
    return CollisionReportResponse(**report)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import json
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
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    # Create tables
    AskCorpusDoc.metadata.create_all(bind=engine)

    # Dependency override
    def get_test_session() -> Session:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Seed data: two servers share a hash, a third server has a unique hash
    with SessionLocal() as db:
        now = datetime.utcnow()
        db.add_all(
            [
                AskCorpusDoc(
                    server_id=1,
                    content_hash="shared_hash",
                    indexed_at=now,
                    snippet="snippet 1",
                    terms="[]",
                ),
                AskCorpusDoc(
                    server_id=2,
                    content_hash="shared_hash",
                    indexed_at=now,
                    snippet="snippet 2",
                    terms="[]",
                ),
                AskCorpusDoc(
                    server_id=3,
                    content_hash="unique_hash",
                    indexed_at=now,
                    snippet="snippet 3",
                    terms="[]",
                ),
            ]
        )
        db.commit()

    # ------------------------------------------------------------------- #
    # Assemble FastAPI app with router and overridden dependency
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session
    app.include_router(router)

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute request and validate contract
    # ------------------------------------------------------------------- #
    resp = client.get("/api/ask-corpus/content-hash-collisions")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()
    assert data["collision_hash_count"] == 1, "Expected exactly one colliding hash"
    assert data["affected_server_count"] == 2, "Expected two servers involved"
    print("PASS")