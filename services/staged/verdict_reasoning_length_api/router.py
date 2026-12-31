"""HTTP surface for verdict reasoning length statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import verdict_reasoning_length

router = APIRouter(prefix="/api", tags=["registry"])


class VerdictReasoningLengthItem(BaseModel):
    verdict: str
    servers: int
    with_reasoning: int
    min_len: int
    avg_len: float
    max_len: int


class VerdictReasoningLengthResponse(BaseModel):
    by_verdict: list[VerdictReasoningLengthItem]
    unscored: int


@router.get(
    "/registry/verdict-reasoning-length",
    response_model=VerdictReasoningLengthResponse,
)
def get_verdict_reasoning_length(
    db: Session = Depends(get_session),
) -> VerdictReasoningLengthResponse:
    return VerdictReasoningLengthResponse(**verdict_reasoning_length(db))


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
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False)
    db = TestSession()

    db.add_all(
        [
            McpServerRegistry(
                server_id="vr-length-safe-1",
                name="safe-1",
                verdict="safe",
                verdict_reasoning="ok",
                confidence=0.9,
            ),
            McpServerRegistry(
                server_id="vr-length-safe-2",
                name="safe-2",
                verdict="safe",
                verdict_reasoning=None,
                confidence=0.8,
            ),
            McpServerRegistry(
                server_id="vr-length-risky-1",
                name="risky-1",
                verdict="risky",
                verdict_reasoning="long reason",
                confidence=0.2,
            ),
            McpServerRegistry(
                server_id="vr-length-unscored-1",
                name="unscored-1",
                verdict=None,
                verdict_reasoning=None,
                confidence=None,
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/verdict-reasoning-length")
    assert response.status_code == 200
    payload = response.json()
    assert payload["unscored"] == 1
    by_verdict = {row["verdict"]: row for row in payload["by_verdict"]}
    assert by_verdict["safe"]["servers"] == 2
    assert by_verdict["safe"]["with_reasoning"] == 1
    assert by_verdict["safe"]["min_len"] == 2
    assert by_verdict["safe"]["avg_len"] == 2.0
    assert by_verdict["safe"]["max_len"] == 2
    assert by_verdict["risky"]["servers"] == 1
    assert by_verdict["risky"]["with_reasoning"] == 1
    assert by_verdict["risky"]["min_len"] == 11
    assert by_verdict["risky"]["avg_len"] == 11.0
    assert by_verdict["risky"]["max_len"] == 11

    db.close()
    test_engine.dispose()
    print("PASS")