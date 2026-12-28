"""HTTP surface for indexed-at age-bucket reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import indexed_at_age_buckets

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class AgeBucket(BaseModel):
    bucket: str
    docs: int
    servers: int


class DuplicateContentHash(BaseModel):
    content_hash: str
    doc_count: int


class IndexedAtAgeBucketsResponse(BaseModel):
    days: int
    generated_at: datetime
    buckets: list[AgeBucket]
    duplicate_content_hashes: list[DuplicateContentHash]


@router.get(
    "/indexed-at-age-buckets",
    response_model=IndexedAtAgeBucketsResponse,
)
def get_indexed_at_age_buckets(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> IndexedAtAgeBucketsResponse:
    payload = indexed_at_age_buckets(db, days)
    return IndexedAtAgeBucketsResponse.model_validate(payload)


if __name__ == "__main__":
    from datetime import timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-1",
                    indexed_at=now - timedelta(hours=12),
                    content_hash="hash-1",
                    snippet="first",
                    terms="alpha",
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    indexed_at=now - timedelta(days=3),
                    content_hash="hash-duplicate",
                    snippet="second",
                    terms="beta",
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    indexed_at=now - timedelta(days=15),
                    content_hash="hash-3",
                    snippet="third",
                    terms="gamma",
                ),
                AskCorpusDoc(
                    server_id="server-4",
                    indexed_at=now - timedelta(days=100),
                    content_hash="hash-duplicate",
                    snippet="fourth",
                    terms="delta",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/ask-corpus/indexed-at-age-buckets",
        params={"days": 365},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert sum(bucket["docs"] for bucket in body["buckets"]) == 4, body
    assert any(
        item["content_hash"] == "hash-duplicate" and item["doc_count"] == 2
        for item in body["duplicate_content_hashes"]
    ), body
    print("PASS")