"""HTTP surface for axis score probability key coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import axis_scores_probs_key_coverage

router = APIRouter(prefix="/api/axis/scores", tags=["axis"])


class KeyCoverage(BaseModel):
    key: str
    count: int


class AxisCoverage(BaseModel):
    axis_name: str
    rows: int
    rows_with_probs: int
    rows_empty: int
    keys: list[KeyCoverage]


class AxisCoverageResponse(BaseModel):
    axes: list[AxisCoverage]
    total_rows: int


@router.get("/probs-key-coverage", response_model=AxisCoverageResponse)
def get_probs_key_coverage(
    db: Session = Depends(get_session),
) -> AxisCoverageResponse:
    return AxisCoverageResponse.model_validate(axis_scores_probs_key_coverage(db))


if __name__ == "__main__":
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
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    McpLlmAxisScore.metadata.create_all(
        engine,
        tables=[McpLlmAxisScore.__table__, McpServerRegistry.__table__],
    )

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-1", name="Server 1", risk_tier="low"),
                McpServerRegistry(server_id="server-2", name="Server 2", risk_tier="high"),
                McpLlmAxisScore(
                    id="score-1",
                    server_id="server-1",
                    axis_name="axis-a",
                    model_version="test-model",
                    probs={"a": 0.5, "b": 0.5},
                ),
                McpLlmAxisScore(
                    id="score-2",
                    server_id="server-2",
                    axis_name="axis-b",
                    model_version="test-model",
                    probs={},
                ),
                McpLlmAxisScore(
                    id="score-3",
                    server_id="server-1",
                    axis_name="axis-c",
                    model_version="test-model",
                    probs=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/axis/scores/probs-key-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["axes"]) == 3
    assert payload["total_rows"] == 3
    assert payload["axes"][0]["rows"] == 1
    assert payload["axes"][0]["rows_with_probs"] == 1
    assert payload["axes"][0]["rows_empty"] == 0
    assert payload["axes"][0]["keys"] == [
        {"key": "a", "count": 1},
        {"key": "b", "count": 1},
    ]
    assert payload["axes"][1]["rows_empty"] == 1
    assert payload["axes"][2]["rows_empty"] == 1
    print("PASS")