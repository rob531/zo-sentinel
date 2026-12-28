"""HTTP surface for the ask-corpus terms-length distribution service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import ask_corpus_terms_length_distribution

router = APIRouter(prefix="/api", tags=["ask-corpus"])


class TermsLengthBucket(BaseModel):
    bucket: str
    count: int


class TopServer(BaseModel):
    server_id: str
    terms_count: int


class TermsLengthDistributionResponse(BaseModel):
    total_docs: int
    unique_servers: int
    mean_terms_per_doc: float
    buckets: list[TermsLengthBucket]
    top_servers: list[TopServer]


@router.get(
    "/ask/corpus/terms-length",
    response_model=TermsLengthDistributionResponse,
)
def get_terms_length_distribution(
    db: Session = Depends(get_session),
) -> TermsLengthDistributionResponse:
    distribution = ask_corpus_terms_length_distribution(db)
    return TermsLengthDistributionResponse(**distribution)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()

    session.add_all(
        [
            AskCorpusDoc(
                server_id="server-0",
                snippet="zero terms",
                terms=[],
                content_hash="hash-0",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-1",
                snippet="one term",
                terms=["term"],
                content_hash="hash-1",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-2",
                snippet="three terms",
                terms=["term-1", "term-2", "term-3"],
                content_hash="hash-2",
                indexed_at=datetime.now(timezone.utc),
            ),
            AskCorpusDoc(
                server_id="server-3",
                snippet="seven terms",
                terms=[f"term-{index}" for index in range(7)],
                content_hash="hash-3",
                indexed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    with TestClient(test_app) as client:
        response = client.get("/api/ask/corpus/terms-length")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_docs"] == 4
        assert sum(bucket["count"] for bucket in payload["buckets"]) == 4
        assert payload["top_servers"][0]["terms_count"] == 7

    print("PASS")