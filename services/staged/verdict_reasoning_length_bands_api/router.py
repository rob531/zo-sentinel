"""HTTP surface for verdict reasoning length bands."""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry

from .logic import verdict_reasoning_length_bands

router = APIRouter(prefix="/api", tags=["verdict-reasoning-length-bands"])


class LengthBand(BaseModel):
    band: str
    min_chars: int
    max_chars: int | None
    count: int


class VerdictReasoningLengthBandsResponse(BaseModel):
    bands: list[LengthBand]
    total: int
    null_count: int
    verdict_breakdown: dict[str, int]


@router.get(
    "/registry/verdict-reasoning-length-bands",
    response_model=VerdictReasoningLengthBandsResponse,
)
def get_verdict_reasoning_length_bands(
    db: Session = Depends(get_session),
) -> VerdictReasoningLengthBandsResponse:
    return VerdictReasoningLengthBandsResponse(
        **verdict_reasoning_length_bands(db)
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="length-test-1",
                    verdict="safe",
                    verdict_reasoning=None,
                ),
                McpServerRegistry(
                    server_id="length-test-2",
                    verdict="safe",
                    verdict_reasoning="x" * 50,
                ),
                McpServerRegistry(
                    server_id="length-test-3",
                    verdict="review",
                    verdict_reasoning="x" * 300,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/verdict-reasoning-length-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["null_count"] == 1
        assert sum(
            band["count"] for band in payload["bands"] if band["band"] == "1-200"
        ) == 1
        assert sum(
            band["count"] for band in payload["bands"] if band["band"] == "201-500"
        ) == 1

    print("PASS")