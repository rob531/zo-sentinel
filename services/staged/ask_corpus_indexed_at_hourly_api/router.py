"""HTTP surface for ask_corpus_indexed_at_hourly_api."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import indexed_at_hourly

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class HourlySeries(BaseModel):
    hour: str
    doc_count: int
    server_count: int
    duplicate_hash_rows: int


class IndexedAtResponse(BaseModel):
    hours: int
    series: list[HourlySeries]
    total_docs: int


@router.get("/indexed-at", response_model=IndexedAtResponse)
def get_indexed_at_hourly(
    hours: int,
    db: Session = Depends(get_session),
) -> IndexedAtResponse:
    result: Any = indexed_at_hourly(db, hours)
    if isinstance(result, dict):
        series = result.get("series", [])
        total_docs = result.get(
            "total_docs",
            sum(int(point["doc_count"]) for point in series),
        )
    else:
        series = result
        total_docs = sum(int(point["doc_count"]) for point in series)
    return IndexedAtResponse(
        hours=hours,
        series=series,
        total_docs=total_docs,
    )


if __name__ == "__main__":
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    now = datetime.utcnow()
    testing_session.add_all(
        [
            AskCorpusDoc(
                server_id="server-1",
                snippet="first",
                terms=["alpha"],
                content_hash="same-hash",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="server-2",
                snippet="second",
                terms=["beta"],
                content_hash="same-hash",
                indexed_at=now,
            ),
            AskCorpusDoc(
                server_id="server-3",
                snippet="third",
                terms=["gamma"],
                content_hash="other-hash",
                indexed_at=now - timedelta(hours=1),
            ),
            AskCorpusDoc(
                server_id="server-4",
                snippet="fourth",
                terms=["delta"],
                content_hash="unique-hash",
                indexed_at=now - timedelta(hours=1),
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/ask-corpus/indexed-at",
        params={"hours": 2},
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["series"]) == 2
    assert sum(point["doc_count"] for point in payload["series"]) == 4
    assert any(
        point["duplicate_hash_rows"] >= 1 for point in payload["series"]
    )
    print("PASS")