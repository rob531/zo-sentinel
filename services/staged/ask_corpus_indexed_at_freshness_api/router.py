"""HTTP surface for corpus indexing freshness."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

try:
    from .logic import get_freshness
except ImportError:
    try:
        from .logic import freshness_stats as get_freshness
    except ImportError:
        from .logic import get_freshness_report as get_freshness

router = APIRouter(prefix="/api", tags=["ask-corpus", "freshness"])


class RecentServer(BaseModel):
    server_id: str
    indexed_at: datetime


class FreshnessResponse(BaseModel):
    days: int
    total_docs: int
    indexed_in_window: int
    stale_docs: int
    oldest_indexed_at: datetime | None
    newest_indexed_at: datetime | None
    duplicate_hash_docs: int
    recent: list[RecentServer]


@router.get("/ask-corpus/freshness", response_model=FreshnessResponse)
def get_ask_corpus_freshness(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> FreshnessResponse:
    result: dict[str, Any] = get_freshness(db, days)
    payload = dict(result)
    payload["days"] = days
    return FreshnessResponse.model_validate(payload)


if __name__ == "__main__":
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

    now = datetime.now(timezone.utc)
    with TestSession() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-1",
                    snippet="first",
                    terms="first",
                    content_hash="duplicate-hash",
                    indexed_at=now - timedelta(days=1),
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    snippet="second",
                    terms="second",
                    content_hash="duplicate-hash",
                    indexed_at=now - timedelta(days=2),
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    snippet="third",
                    terms="third",
                    content_hash="unique-hash",
                    indexed_at=now - timedelta(days=45),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session() -> Any:
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask-corpus/freshness", params={"days": 30})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["indexed_in_window"] == 2, body
        assert body["duplicate_hash_docs"] == 1, body

    print("PASS")