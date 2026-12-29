from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry
from .logic import *

router = APIRouter(prefix="/api", tags=["registry-verdict-reasoning-length-band"])


class LengthBand(BaseModel):
    band: Literal["empty", "1-50", "51-200", "201-600", "600+"]
    count: int


class VerdictStatistics(BaseModel):
    verdict: str
    count: int
    mean_length: float
    empty_count: int


class LengthBandResponse(BaseModel):
    bands: list[LengthBand]
    by_verdict: list[VerdictStatistics]
    total: int
    generated_at: str


def _band_for_length(length: int) -> str:
    if length == 0:
        return "empty"
    if length <= 50:
        return "1-50"
    if length <= 200:
        return "51-200"
    if length <= 600:
        return "201-600"
    return "600+"


@router.get(
    "/registry/verdict-reasoning-length-bands",
    response_model=LengthBandResponse,
)
def get_verdict_reasoning_length_bands(
    verdict: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> LengthBandResponse:
    statement = select(
        McpServerRegistry.verdict,
        McpServerRegistry.verdict_reasoning,
    )
    if verdict is not None:
        statement = statement.where(McpServerRegistry.verdict == verdict)

    rows = db.execute(statement).all()

    band_counts = {
        "empty": 0,
        "1-50": 0,
        "51-200": 0,
        "201-600": 0,
        "600+": 0,
    }
    grouped: dict[str, dict[str, int]] = {}

    for row_verdict, reasoning in rows:
        length = 0 if reasoning is None else len(reasoning)
        band_counts[_band_for_length(length)] += 1

        label = str(row_verdict) if row_verdict is not None else "unknown"
        entry = grouped.setdefault(label, {"count": 0, "empty_count": 0})
        entry["count"] += 1
        if length == 0:
            entry["empty_count"] += 1

    aggregate_statement = select(
        McpServerRegistry.verdict,
        func.avg(func.length(McpServerRegistry.verdict_reasoning)),
    ).group_by(McpServerRegistry.verdict)
    if verdict is not None:
        aggregate_statement = aggregate_statement.where(McpServerRegistry.verdict == verdict)

    averages = {
        str(row_verdict) if row_verdict is not None else "unknown": float(mean_length or 0)
        for row_verdict, mean_length in db.execute(aggregate_statement).all()
    }

    return LengthBandResponse(
        bands=[
            LengthBand(band=band, count=count)
            for band, count in band_counts.items()
        ],
        by_verdict=[
            VerdictStatistics(
                verdict=label,
                count=values["count"],
                mean_length=averages.get(label, 0.0),
                empty_count=values["empty_count"],
            )
            for label, values in sorted(grouped.items())
        ],
        total=len(rows),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="selftest-1", verdict="approved"),
                McpServerRegistry(
                    server_id="selftest-2",
                    verdict="approved",
                    verdict_reasoning="x" * 30,
                ),
                McpServerRegistry(
                    server_id="selftest-3",
                    verdict="rejected",
                    verdict_reasoning="",
                ),
                McpServerRegistry(
                    server_id="selftest-4",
                    verdict="rejected",
                    verdict_reasoning="x" * 300,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/registry/verdict-reasoning-length-bands"
    )
    assert response.status_code == 200
    payload = response.json()
    assert sum(item["count"] for item in payload["bands"]) == 4
    assert next(item["count"] for item in payload["bands"] if item["band"] == "empty") == 2
    assert {item["verdict"] for item in payload["by_verdict"]} == {"approved", "rejected"}
    assert all(item["count"] == 2 for item in payload["by_verdict"])
    print("PASS")