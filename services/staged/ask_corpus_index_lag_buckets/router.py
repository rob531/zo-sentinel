"""HTTP surface for ask-corpus index lag buckets."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_index_lag_buckets

router = APIRouter(prefix="/api/ask/corpus", tags=["ask-corpus"])


class IndexLagBucket(BaseModel):
    bucket: str
    count: int


class IndexLagBucketsResponse(BaseModel):
    buckets: list[IndexLagBucket]
    total: int
    servers_with_reindex: int
    as_of: datetime


@router.get(
    "/index-lag-buckets",
    response_model=IndexLagBucketsResponse,
)
def get_index_lag_buckets(
    db: Session = Depends(get_session),
    now: Optional[datetime] = None,
) -> IndexLagBucketsResponse:
    """Return the age distribution of indexed ask-corpus documents."""
    result = compute_index_lag_buckets(db, now=now)
    return IndexLagBucketsResponse(**result)


if __name__ == "__main__":
    from datetime import timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import AskCorpusDoc

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_session = TestSession()

    now = datetime(2025, 1, 10, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        AskCorpusDoc(
            server_id="server-1",
            indexed_at=now - timedelta(hours=1),
            content_hash="hash-1",
        ),
        AskCorpusDoc(
            server_id="server-2",
            indexed_at=now - timedelta(hours=12),
            content_hash="hash-2",
        ),
        AskCorpusDoc(
            server_id="server-3",
            indexed_at=now - timedelta(hours=48),
            content_hash="hash-3",
        ),
        AskCorpusDoc(
            server_id="server-4",
            indexed_at=now - timedelta(hours=200),
            content_hash="hash-4",
        ),
    ]
    test_session.add_all(rows)
    test_session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: test_session

    with TestClient(that_app) as client:
        response = client.get(
            "/api/ask/corpus/index-lag-buckets",
            params={"now": now.isoformat()},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 4, payload
        assert payload["buckets"][0]["count"] == 2, payload

    test_session.close()
    test_engine.dispose()
    print("PASS")