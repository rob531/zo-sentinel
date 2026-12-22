"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Reads from the real DB via Depends(get_session)
and delegates to the service logic (imported from .logic for symmetry with
other services). The endpoint returns a summary of critical/danger
probability profiles per risk axis.
"""
from __future__ import annotations

from datetime import datetime, timezone
from collections import defaultdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, case, distinct
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpLlmAxisScore

# The service logic is imported for parity with other services.
# It is not used directly here to keep the router self‑contained.
from .logic import axis_critical_danger_profile  # noqa: F401

router = APIRouter(prefix="/api", tags=["axis_critical_danger_profile"])


_ALLOWED_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


class AxisCritProfile(BaseModel):
    axis_name: str
    rows: int
    server_count: int
    avg_p_top: float | None = Field(default=None, alias="avg_p_top")
    avg_p_critical: float | None = Field(default=None, alias="avg_p_critical")
    avg_p_danger: float | None = Field(default=None, alias="avg_p_danger")
    max_p_critical: float | None = Field(default=None, alias="max_p_critical")
    max_p_danger: float | None = Field(default=None, alias="max_p_danger")
    critical_ge_50: int
    escalated_rows: int
    critical_bands: dict[str, int]


class AxisCritProfileResponse(BaseModel):
    generated_at: str
    axis_count: int
    unknown_axes: int
    axes: list[AxisCritProfile]


@router.get(
    "/scores/axis-critical-danger-profile",
    response_model=AxisCritProfileResponse,
)
def get_axis_critical_danger_profile(
    db: Session = Depends(get_session),
) -> AxisCritProfileResponse:
    """
    Return aggregated critical/danger statistics per risk axis.
    """
    # ------------------------------------------------------------------
    # Aggregate per‑axis statistics.
    # ------------------------------------------------------------------
    agg = (
        db.query(
            McpLlmAxisScore.axis_name.label("axis_name"),
            func.count().label("rows"),
            func.avg(McpLlmAxisScore.p_top).label("avg_p_top"),
            func.avg(McpLlmAxisScore.p_critical).label("avg_p_critical"),
            func.avg(McpLlmAxisScore.p_danger).label("avg_p_danger"),
            func.max(McpLlmAxisScore.p_critical).label("max_p_critical"),
            func.max(McpLlmAxisScore.p_danger).label("max_p_danger"),
            func.sum(
                case((McpLlmAxisScore.p_critical >= 0.5, 1), else_=0)
            ).label("critical_ge_50"),
            func.sum(
                case((McpLlmAxisScore.escalated.is_(True), 1), else_=0)
            ).label("escalated_rows"),
            func.count(distinct(McpLlmAxisScore.server_id)).label("server_count"),
        )
        .group_by(McpLlmAxisScore.axis_name)
        .all()
    )

    # ------------------------------------------------------------------
    # Count unknown axes.
    # ------------------------------------------------------------------
    unknown_axes = (
        db.query(func.count())
        .filter(~McpLlmAxisScore.axis_name.in_(_ALLOWED_AXES))
        .scalar()
    )

    # ------------------------------------------------------------------
    # Build histogram of p_critical per axis.
    # ------------------------------------------------------------------
    bucket_bounds = [0.0, 0.1, 0.25, 0.5, 0.75, 1.0]
    bucket_labels = [
        "0-0.1",
        "0.1-0.25",
        "0.25-0.5",
        "0.5-0.75",
        "0.75-1.0",
    ]

    # Gather all p_critical values per axis.
    axis_to_pcrit: dict[str, list[float]] = defaultdict(list)
    for row in db.query(McpLlmAxisScore.axis_name, McpLlmAxisScore.p_critical).all():
        axis, p = row
        if p is not None:
            axis_to_pcrit[axis].append(p)

    # Compute band counts.
    axis_to_bands: dict[str, dict[str, int]] = {}
    for axis, values in axis_to_pcrit.items():
        bands = {label: 0 for label in bucket_labels}
        for p in values:
            for i in range(len(bucket_bounds) - 1):
                lo, hi = bucket_bounds[i], bucket_bounds[i + 1]
                if lo <= p <= hi:
                    bands[bucket_labels[i]] += 1
                    break
        axis_to_bands[axis] = bands

    # ------------------------------------------------------------------
    # Assemble response objects.
    # ------------------------------------------------------------------
    axes_profiles: list[AxisCritProfile] = []
    for rec in agg:
        axis_name: str = rec.axis_name
        if axis_name not in _ALLOWED_AXES:
            continue
        bands = axis_to_bands.get(axis_name, {label: 0 for label in bucket_labels})
        profile = AxisCritProfile(
            axis_name=axis_name,
            rows=rec.rows,
            server_count=rec.server_count,
            avg_p_top=rec.avg_p_top,
            avg_p_critical=rec.avg_p_critical,
            avg_p_danger=rec.avg_p_danger,
            max_p_critical=rec.max_p_critical,
            max_p_danger=rec.max_p_danger,
            critical_ge_50=rec.critical_ge_50,
            escalated_rows=rec.escalated_rows,
            critical_bands=bands,
        )
        axes_profiles.append(profile)

    axes_profiles.sort(key=lambda a: a.axis_name)

    response = AxisCritProfileResponse(
        generated_at=datetime.now(timezone.utc).isoformat(),
        axis_count=len(axes_profiles),
        unknown_axes=unknown_axes,
        axes=axes_profiles,
    )
    return response


# ----------------------------------------------------------------------
# Self‑test when run as a script.
# ----------------------------------------------------------------------
if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite for testing.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def get_test_session() -> Session:  # pragma: no cover
        return TestSession()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    # Seed test data.
    with TestSession() as sess:
        rows = [
            McpLlmAxisScore(
                id=1,
                server_id=1,
                axis_name="overall_risk",
                model_version="v1",
                p_critical=0.05,
                p_danger=0.1,
                p_top=0.2,
                escalated=False,
                escalated_to=None,
                decision_rule_version="dr1",
                probs="{}",
                label="low",
                label_index=0,
                adapter_sha256="a" * 64,
            ),
            McpLlmAxisScore(
                id=2,
                server_id=2,
                axis_name="overall_risk",
                model_version="v1",
                p_critical=0.6,
                p_danger=0.4,
                p_top=0.5,
                escalated=False,
                escalated_to=None,
                decision_rule_version="dr1",
                probs="{}",
                label="medium",
                label_index=1,
                adapter_sha256="b" * 64,
            ),
            McpLlmAxisScore(
                id=3,
                server_id=3,
                axis_name="auth_strength",
                model_version="v1",
                p_critical=0.9,
                p_danger=0.05,
                p_top=0.95,
                escalated=True,
                escalated_to="team",
                decision_rule_version="dr1",
                probs="{}",
                label="high",
                label_index=2,
                adapter_sha256="c" * 64,
            ),
        ]
        sess.add_all(rows)
        sess.commit()

        # Call the endpoint directly.
        resp = get_axis_critical_danger_profile(db=sess)

        # Assertions.
        assert resp.axis_count == 2, "expected two known axes"
        assert resp.unknown_axes == 0, "no unknown axes in test data"
        # Find the auth_strength profile.
        auth_profile = next(
            (a for a in resp.axes if a.axis_name == "auth_strength"), None
        )
        assert auth_profile is not None, "auth_strength profile missing"
        assert auth_profile.critical_ge_50 == 1, "critical_ge_50 should be 1"
        assert auth_profile.escalated_rows == 1, "escalated_rows should be 1"
        for ax in resp.axes:
            assert ax.axis_name in _ALLOWED_AXES, f"unexpected axis {ax.axis_name}"
        print("PASS")