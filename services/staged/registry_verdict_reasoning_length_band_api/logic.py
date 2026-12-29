from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


class LengthBandCount(BaseModel):
    band: str
    count: int


class VerdictLengthStats(BaseModel):
    verdict: str
    count: int
    mean_length: float
    empty_count: int


class LengthBandResponse(BaseModel):
    bands: List[LengthBandCount]
    by_verdict: List[VerdictLengthStats]
    total: int
    generated_at: str


BAND_NAMES = ("empty", "1-50", "51-200", "201-600", "600+")


def _length_band(length: int) -> str:
    if length <= 0:
        return "empty"
    if length <= 50:
        return "1-50"
    if length <= 200:
        return "51-200"
    if length <= 600:
        return "201-600"
    return "600+"


def get_length_bands(db: Session, verdict: Optional[str] = None) -> Dict[str, object]:
    """Compute reasoning-length bands and per-verdict statistics."""
    lengths_query = select(func.length(McpServerRegistry.verdict_reasoning))
    aggregate_query = select(
        McpServerRegistry.verdict,
        func.count(),
        func.avg(func.length(McpServerRegistry.verdict_reasoning)),
    )

    if verdict is not None:
        lengths_query = lengths_query.where(McpServerRegistry.verdict == verdict)
        aggregate_query = aggregate_query.where(McpServerRegistry.verdict == verdict)

    lengths = db.execute(lengths_query).all()
    counts = {band: 0 for band in BAND_NAMES}
    empty_counts: Dict[str, int] = {}

    for (length,) in lengths:
        normalized_length = int(length or 0)
        counts[_length_band(normalized_length)] += 1

    aggregate_rows = db.execute(
        aggregate_query.group_by(McpServerRegistry.verdict)
    ).all()

    by_verdict: List[VerdictLengthStats] = []
    for row_verdict, count, mean_length in aggregate_rows:
        label = row_verdict if row_verdict is not None else "unknown"
        count = int(count)
        by_verdict.append(
            VerdictLengthStats(
                verdict=str(label),
                count=count,
                mean_length=float(mean_length or 0.0),
                empty_count=empty_counts.get(str(label), 0),
            )
        )

    # Empty counts are derived from the same scoped rows as the band counts.
    for row in db.execute(
        select(McpServerRegistry.verdict, McpServerRegistry.verdict_reasoning)
    ).all():
        row_verdict, reasoning = row
        if verdict is not None and row_verdict != verdict:
            continue
        label = str(row_verdict if row_verdict is not None else "unknown")
        if reasoning is None or len(reasoning) == 0:
            empty_counts[label] = empty_counts.get(label, 0) + 1

    for stats in by_verdict:
        stats.empty_count = empty_counts.get(stats.verdict, 0)

    total = sum(counts.values())
    return {
        "bands": [
            {"band": band, "count": counts[band]}
            for band in BAND_NAMES
        ],
        "by_verdict": [stats.model_dump() for stats in by_verdict],
        "total": total,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def registry_verdict_reasoning_length_bands(
    db: Session, verdict: Optional[str] = None
) -> Dict[str, object]:
    """Public computation entry point for the length-band service."""
    return get_length_bands(db, verdict)


router = APIRouter(prefix="/api")


@router.get(
    "/registry/verdict-reasoning-length-bands",
    response_model=LengthBandResponse,
)
def verdict_reasoning_length_bands(
    verdict: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return registry_verdict_reasoning_length_bands(db, verdict)


app = FastAPI(title="registry_verdict_reasoning_length_band_api")
app.include_router(router)


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    db.add_all(
        [
            McpServerRegistry(
                server_id="self-test-1",
                verdict="pass",
                verdict_reasoning=None,
            ),
            McpServerRegistry(
                server_id="self-test-2",
                verdict="pass",
                verdict_reasoning="",
            ),
            McpServerRegistry(
                server_id="self-test-3",
                verdict="review",
                verdict_reasoning="x" * 30,
            ),
            McpServerRegistry(
                server_id="self-test-4",
                verdict="review",
                verdict_reasoning="y" * 300,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    app.dependency_overrides[get_session] = override_get_session
    try:
        response = TestClient(app).get(
            "/api/registry/verdict-reasoning-length-bands"
        )
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["count"] for item in payload["bands"]) == 4
        empty = next(item for item in payload["bands"] if item["band"] == "empty")
        assert empty["count"] == 2
        verdict_counts = {
            item["verdict"]: item["count"] for item in payload["by_verdict"]
        }
        assert verdict_counts == {"pass": 2, "review": 2}
    finally:
        app.dependency_overrides.pop(get_session, None)
        db.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()