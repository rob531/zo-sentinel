from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.models import McpLlmAxisScore

try:
    from .logic import axis_score_adapter_sha256_coverage
except ImportError:
    try:
        from .logic import adapter_sha256_coverage as axis_score_adapter_sha256_coverage
    except ImportError:
        from .logic import adapter_sha256_coverage_summary as axis_score_adapter_sha256_coverage


router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class AdapterCoverage(BaseModel):
    adapter_sha256: str | None
    server_count: int
    axis_count: int
    score_count: int
    is_dominant: bool


class AdapterCoverageResponse(BaseModel):
    days: int
    distinct_adapters: int
    null_adapter_rows: int
    adapters: list[AdapterCoverage]


@router.get("/adapter-coverage", response_model=AdapterCoverageResponse)
def get_adapter_coverage(
    days: int = 30, db: Session = Depends(get_session)
) -> AdapterCoverageResponse:
    effective_days = max(1, min(365, days))
    result = axis_score_adapter_sha256_coverage(db, effective_days)
    return AdapterCoverageResponse(
        days=effective_days,
        distinct_adapters=result["distinct_adapters"],
        null_adapter_rows=result["null_adapter_rows"],
        adapters=[AdapterCoverage(**item) for item in result["adapters"]],
    )


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.now(timezone.utc)
    rows = [
        McpLlmAxisScore(
            id=1,
            adapter_sha256="a" * 64,
            model_version="model-a",
            server_id="server-1",
            axis_name="quality",
            scored_at=now,
        ),
        McpLlmAxisScore(
            id=2,
            adapter_sha256="a" * 64,
            model_version="model-a",
            server_id="server-2",
            axis_name="safety",
            scored_at=now,
        ),
        McpLlmAxisScore(
            id=3,
            adapter_sha256="b" * 64,
            model_version="model-b",
            server_id="server-1",
            axis_name="quality",
            scored_at=now,
        ),
        McpLlmAxisScore(
            id=4,
            adapter_sha256=None,
            model_version="model-c",
            server_id="server-3",
            axis_name="quality",
            scored_at=now,
        ),
    ]

    with session_factory() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/axis-scores/adapter-coverage", params={"days": 30})
        assert response.status_code == 200
        payload = response.json()
        assert payload["distinct_adapters"] == 2
        assert payload["null_adapter_rows"] == 1
        assert sum(1 for item in payload["adapters"] if item["is_dominant"]) == 1

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()