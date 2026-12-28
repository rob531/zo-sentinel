"""HTTP surface for corpus index freshness reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc, McpServerRegistry

try:
    from .logic import ask_corpus_index_age_cohort as _compute_index_freshness
except ImportError:
    try:
        from .logic import corpus_index_age_cohort as _compute_index_freshness
    except ImportError:
        try:
            from .logic import get_index_freshness as _compute_index_freshness
        except ImportError:
            from .logic import index_freshness as _compute_index_freshness

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class AgeCohort(BaseModel):
    bucket: str
    count: int


class IndexFreshnessResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    distinct_hashes: int
    duplicate_hash_rows: int
    orphan_rows: int
    cohorts: list[AgeCohort]


@router.get("/index-freshness", response_model=IndexFreshnessResponse)
def get_index_freshness(
    db: Session = Depends(get_session),
) -> IndexFreshnessResponse:
    return IndexFreshnessResponse(**_compute_index_freshness(db))


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as db:
        for server_id in ("server-1", "server-2", "server-3", "server-4"):
            db.add(McpServerRegistry(server_id=server_id))

        newest = datetime.now(timezone.utc).replace(microsecond=0)
        rows = (
            AskCorpusDoc(
                server_id="server-1",
                snippet="one",
                terms="alpha",
                content_hash="hash-1",
                indexed_at=newest,
            ),
            AskCorpusDoc(
                server_id="server-2",
                snippet="two",
                terms="beta",
                content_hash="hash-1",
                indexed_at=newest - timedelta(days=2),
            ),
            AskCorpusDoc(
                server_id="server-3",
                snippet="three",
                terms="gamma",
                content_hash="hash-2",
                indexed_at=newest - timedelta(days=10),
            ),
            AskCorpusDoc(
                server_id="server-4",
                snippet="four",
                terms="delta",
                content_hash="hash-3",
                indexed_at=newest - timedelta(days=45),
            ),
            AskCorpusDoc(
                server_id="orphan-server",
                snippet="five",
                terms="epsilon",
                content_hash="hash-4",
                indexed_at=newest,
            ),
        )
        db.add_all(rows)
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: db

        response = TestClient(test_app).get("/api/ask-corpus/index-freshness")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 5
        assert payload["duplicate_hash_rows"] == 2
        assert payload["orphan_rows"] == 1
        assert len(payload["cohorts"]) == 4

    print("PASS")


if __name__ == "__main__":
    _self_test()