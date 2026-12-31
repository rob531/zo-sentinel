"""HTTP surface for the ask-corpus document-size summary."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import summarize_doc_sizes

router = APIRouter(prefix="/api", tags=["ask_corpus_doc_size_api"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class DocSizeResponse(BaseModel):
    total_docs: int
    servers: int
    buckets: list[BucketCount]
    avg_snippet_chars: float
    median_snippet_chars: float
    generated_at: datetime


@router.get("/corpus/doc-size", response_model=DocSizeResponse)
def get_corpus_doc_size(db: Session = Depends(get_session)) -> DocSizeResponse:
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.snippet)
    ).all()
    payload = dict(
        summarize_doc_sizes(
            [
                {"server_id": row.server_id, "snippet": row.snippet}
                for row in rows
            ]
        )
    )
    payload.setdefault("generated_at", datetime.now(timezone.utc))
    return DocSizeResponse(**payload)


if __name__ == "__main__":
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
    TestingSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)

    db = TestingSession()
    db.add_all(
        [
            AskCorpusDoc(
                server_id="server-1",
                content_hash="hash-1",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 50,
            ),
            AskCorpusDoc(
                server_id="server-2",
                content_hash="hash-2",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 300,
            ),
            AskCorpusDoc(
                server_id="server-3",
                content_hash="hash-3",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 900,
            ),
            AskCorpusDoc(
                server_id="server-4",
                content_hash="hash-4",
                indexed_at=datetime.now(timezone.utc),
                snippet="x" * 5000,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/corpus/doc-size")
        assert response.status_code == 200
        body = response.json()
        assert body["total_docs"] == 4
        assert body["servers"] == 4
        assert [bucket["count"] for bucket in body["buckets"]] == [1, 1, 1, 1]
        assert body["median_snippet_chars"] == 450

    print("PASS")