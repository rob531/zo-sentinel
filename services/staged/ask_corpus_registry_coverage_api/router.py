"""HTTP surface for ask-corpus registry coverage."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc, McpServerRegistry

try:
    from .logic import registry_coverage
except ImportError:
    try:
        from .logic import get_registry_coverage as registry_coverage
    except ImportError:
        from .logic import compute_registry_coverage as registry_coverage

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class RegistryCoverageSource(BaseModel):
    registry_source: Optional[str]
    registry_servers: int
    indexed_servers: int
    coverage_ratio: float
    stale_indexed_servers: int


class RegistryCoverageTotals(BaseModel):
    registry_servers: int
    indexed_servers: int
    stale_servers: int


class RegistryCoverageResponse(BaseModel):
    generated_at: datetime
    sources: list[RegistryCoverageSource]
    totals: RegistryCoverageTotals


@router.get("/registry-coverage", response_model=RegistryCoverageResponse)
def get_registry_coverage(db: Session = Depends(get_session)) -> RegistryCoverageResponse:
    return RegistryCoverageResponse(**registry_coverage(db))


def _self_test() -> None:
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
    McpServerRegistry.__table__.create(engine)
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    now = datetime.utcnow()
    registry_rows = [
        McpServerRegistry(server_id="srv-1", registry_source="alpha", name="one"),
        McpServerRegistry(server_id="srv-2", registry_source="alpha", name="two"),
        McpServerRegistry(server_id="srv-3", registry_source="alpha", name="three"),
        McpServerRegistry(server_id="srv-4", registry_source="beta", name="four"),
        McpServerRegistry(server_id="srv-5", registry_source="beta", name="five"),
    ]
    corpus_rows = [
        AskCorpusDoc(
            server_id="srv-1",
            terms="python",
            content_hash="hash-1",
            indexed_at=now - timedelta(days=8),
        ),
        AskCorpusDoc(
            server_id="srv-4",
            terms="security",
            content_hash="hash-4",
            indexed_at=now - timedelta(days=1),
        ),
    ]

    db = session_factory()
    try:
        db.add_all(registry_rows)
        db.add_all(corpus_rows)
        db.commit()
    finally:
        db.close()

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/ask-corpus/registry-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["indexed_servers"] == 2
        assert payload["totals"]["stale_servers"] == 1
        assert {source["registry_source"] for source in payload["sources"]} == {
            "alpha",
            "beta",
        }

    print("PASS")


if __name__ == "__main__":
    _self_test()