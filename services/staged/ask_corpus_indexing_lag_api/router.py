"""HTTP surface for corpus indexing-lag reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import compute_indexing_lag

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class ServerLag(BaseModel):
    server_id: str
    indexed_at: datetime
    age_seconds: float
    lag_band: Literal["fresh", "stale", "very_stale"]


class IndexingLagResponse(BaseModel):
    count: int
    lag_bands: dict[str, int]
    servers: list[ServerLag]
    as_of: datetime


def _utc_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@router.get("/indexing-lag", response_model=IndexingLagResponse)
def get_indexing_lag(
    lag_band: Literal["fresh", "stale", "very_stale"] | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_session),
) -> IndexingLagResponse:
    now = datetime.now(timezone.utc)
    result = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.indexed_at)
    ).all()

    rows = [
        {
            "server_id": server_id,
            "indexed_at": _utc_timestamp(indexed_at),
        }
        for server_id, indexed_at in result
    ]

    entries = compute_indexing_lag(rows, now)
    if lag_band is not None:
        entries = [entry for entry in entries if entry["lag_band"] == lag_band]
    if limit is not None:
        entries = entries[:limit]

    lag_bands = {"fresh": 0, "stale": 0, "very_stale": 0}
    for entry in entries:
        lag_bands[entry["lag_band"]] += 1

    return IndexingLagResponse(
        count=len(entries),
        lag_bands=lag_bands,
        servers=[ServerLag(**entry) for entry in entries],
        as_of=now,
    )


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    seed_now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="fresh-server",
                    snippet="fresh",
                    terms="fresh",
                    content_hash="hash-fresh",
                    indexed_at=seed_now - timedelta(hours=1),
                ),
                AskCorpusDoc(
                    server_id="stale-server",
                    snippet="stale",
                    terms="stale",
                    content_hash="hash-stale",
                    indexed_at=seed_now - timedelta(days=2),
                ),
                AskCorpusDoc(
                    server_id="very-stale-server",
                    snippet="very stale",
                    terms="very-stale",
                    content_hash="hash-very-stale",
                    indexed_at=seed_now - timedelta(days=10),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/ask-corpus/indexing-lag")
        assert response.status_code == 200
        payload = response.json()
        assert payload["lag_bands"] == {"fresh": 1, "stale": 1, "very_stale": 1}
        assert payload["count"] == 3
        assert all(
            entry["lag_band"] in {"fresh", "stale", "very_stale"}
            for entry in payload["servers"]
        )

    print("PASS")