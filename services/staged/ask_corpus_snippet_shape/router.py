"""HTTP surface for the ask-corpus snippet-shape service."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import corpus_snippet_shape

router = APIRouter(prefix="/api/ask", tags=["ask-corpus"])


class SnippetLengthBucket(BaseModel):
    bucket: str
    count: int


class TermCountBucket(BaseModel):
    term_count: int
    count: int


class DuplicateHash(BaseModel):
    content_hash: str
    occurrences: int


class SnippetLengthSummary(BaseModel):
    min: int
    max: int
    mean: float
    buckets: list[SnippetLengthBucket]


class IndexAgeBuckets(BaseModel):
    lt_1d: int
    d1_7: int
    d7_30: int
    gt_30: int


class CorpusSnippetShapeResponse(BaseModel):
    total_docs: int
    distinct_servers: int
    snippet_length: SnippetLengthSummary
    term_counts: list[TermCountBucket]
    duplicate_hashes: list[DuplicateHash]
    index_age_buckets: IndexAgeBuckets


@router.get(
    "/corpus-snippet-shape",
    response_model=CorpusSnippetShapeResponse,
)
def get_corpus_snippet_shape(
    db: Session = Depends(get_session),
    bucket_size: int = Query(default=200, ge=1),
) -> CorpusSnippetShapeResponse:
    return CorpusSnippetShapeResponse.model_validate(
        corpus_snippet_shape(db, bucket_size=bucket_size)
    )


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="self-test-1",
                    snippet="",
                    terms=[],
                    content_hash="self-test-hash-1",
                    indexed_at=now,
                ),
                AskCorpusDoc(
                    server_id="self-test-2",
                    snippet="one two three four five",
                    terms=["one", "two", "three", "four", "five"],
                    content_hash="self-test-hash-1",
                    indexed_at=now,
                ),
                AskCorpusDoc(
                    server_id="self-test-3",
                    snippet="three terms",
                    terms=["three", "terms"],
                    content_hash="self-test-hash-2",
                    indexed_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask/corpus-snippet-shape")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_docs"] == 3
        assert payload["distinct_servers"] in {2, 3}
        assert any(
            bucket["term_count"] == 5 for bucket in payload["term_counts"]
        )
        assert len(payload["duplicate_hashes"]) == 1
        assert payload["duplicate_hashes"][0]["occurrences"] == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()