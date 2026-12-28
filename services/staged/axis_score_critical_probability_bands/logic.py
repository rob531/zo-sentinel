"""logic.py -- data/computation layer for critical-probability bands."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


class CriticalProbabilityBand(BaseModel):
    axis_name: str
    lower: float
    upper: float
    count: int
    escalated_count: int


class CriticalProbabilityBandsResponse(BaseModel):
    bands: List[CriticalProbabilityBand]
    axes: List[str]
    total_scores: int
    generated_at: str


def _band_bounds(band_width: float) -> List[tuple[float, float]]:
    number_of_bands = max(1, int(math.ceil(1.0 / band_width)))
    bounds: List[tuple[float, float]] = []
    for index in range(number_of_bands):
        lower = round(index * band_width, 12)
        upper = round(min((index + 1) * band_width, 1.0), 12)
        if upper <= lower:
            upper = round(min(lower + band_width, 1.0), 12)
        if upper <= lower:
            upper = 1.0
        bounds.append((lower, upper))
    return bounds


def _bucket_expression(band_width: float):
    probability = McpLlmAxisScore.p_critical
    whens = []
    bounds = _band_bounds(band_width)
    for index, (lower, upper) in enumerate(bounds):
        if index == len(bounds) - 1:
            condition = and_(probability >= lower, probability <= 1.0)
        else:
            condition = and_(probability >= lower, probability < upper)
        whens.append((condition, lower))
    return case(*whens, else_=None), bounds


def get_critical_probability_bands(
    db: Session,
    axis_name: Optional[str] = None,
    band_width: float = 0.1,
) -> CriticalProbabilityBandsResponse:
    """Return the distribution of CRITICAL probabilities by risk axis."""
    if axis_name is not None and axis_name not in AXIS_NAMES:
        raise ValueError("axis_name must be one of the supported risk axes")
    if not math.isfinite(band_width) or band_width <= 0 or band_width > 1:
        raise ValueError("band_width must be greater than 0 and no greater than 1")

    bucket, bounds = _bucket_expression(band_width)
    conditions = []
    if axis_name is not None:
        conditions.append(McpLlmAxisScore.axis_name == axis_name)

    statement = (
        select(
            McpLlmAxisScore.axis_name,
            bucket.label("lower_bound"),
            func.count().label("band_count"),
            func.sum(
                case((McpLlmAxisScore.escalated.is_(True), 1), else_=0)
            ).label("escalated_count"),
        )
        .where(*conditions)
        .group_by(McpLlmAxisScore.axis_name, bucket)
        .order_by(McpLlmAxisScore.axis_name, bucket)
    )
    rows = db.execute(statement).all()

    total_statement = select(func.count()).select_from(McpLlmAxisScore)
    if axis_name is not None:
        total_statement = total_statement.where(McpLlmAxisScore.axis_name == axis_name)
    total_scores = int(db.execute(total_statement).scalar() or 0)

    axes_statement = select(McpLlmAxisScore.axis_name).distinct()
    if axis_name is not None:
        axes_statement = axes_statement.where(McpLlmAxisScore.axis_name == axis_name)
    axes = sorted(
        axis for axis in db.execute(axes_statement).scalars().all() if axis is not None
    )

    bands: List[CriticalProbabilityBand] = []
    for axis, lower_bound, count, escalated_count in rows:
        if lower_bound is None:
            continue
        lower = round(float(lower_bound), 12)
        matching_upper = next(
            (upper for band_lower, upper in bounds if abs(band_lower - lower) < 1e-9),
            min(lower + band_width, 1.0),
        )
        bands.append(
            CriticalProbabilityBand(
                axis_name=str(axis),
                lower=lower,
                upper=round(float(matching_upper), 12),
                count=int(count),
                escalated_count=int(escalated_count or 0),
            )
        )

    return CriticalProbabilityBandsResponse(
        bands=bands,
        axes=axes,
        total_scores=total_scores,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


# Alias retained for callers that use the service's computation naming.
build_critical_probability_bands = get_critical_probability_bands


router = APIRouter()


@router.get(
    "/axis-scores/critical-bands",
    response_model=CriticalProbabilityBandsResponse,
)
def critical_probability_bands(
    axis_name: Optional[str] = Query(default=None),
    band_width: float = Query(default=0.1),
    db: Session = Depends(get_session),
) -> CriticalProbabilityBandsResponse:
    try:
        return get_critical_probability_bands(
            db,
            axis_name=axis_name,
            band_width=band_width,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-1",
                    axis_name="auth_strength",
                    p_critical=0.0,
                    escalated=False,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-2",
                    axis_name="auth_strength",
                    p_critical=0.05,
                    escalated=True,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-3",
                    axis_name="auth_strength",
                    p_critical=0.1,
                    escalated=False,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-4",
                    axis_name="data_sensitivity",
                    p_critical=0.2,
                    escalated=False,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=5,
                    server_id="server-5",
                    axis_name="data_sensitivity",
                    p_critical=0.3,
                    escalated=True,
                    model_version="test-model",
                ),
                McpLlmAxisScore(
                    id=6,
                    server_id="server-6",
                    axis_name="data_sensitivity",
                    p_critical=0.4,
                    escalated=False,
                    model_version="test-model",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/axis-scores/critical-bands")
        assert response.status_code == 200
        payload = response.json()
        assert set(payload["axes"]) == {"auth_strength", "data_sensitivity"}
        auth_bands = [
            band
            for band in payload["bands"]
            if band["axis_name"] == "auth_strength"
        ]
        assert sum(band["count"] for band in auth_bands) == 3
        assert all("escalated_count" in band for band in payload["bands"])

    print("PASS")