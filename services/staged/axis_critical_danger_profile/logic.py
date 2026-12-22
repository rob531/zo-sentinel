"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


KNOWN_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

_BANDS = (
    ("0.00-0.10", 0.0, 0.1),
    ("0.10-0.25", 0.1, 0.25),
    ("0.25-0.50", 0.25, 0.5),
    ("0.50-0.75", 0.5, 0.75),
    ("0.75-1.00", 0.75, 1.0),
)


def _band_count_expression(lower: float, upper: float, final: bool = False) -> Any:
    if final:
        condition = (McpLlmAxisScore.p_critical >= lower) & (
            McpLlmAxisScore.p_critical <= upper
        )
    else:
        condition = (McpLlmAxisScore.p_critical >= lower) & (
            McpLlmAxisScore.p_critical < upper
        )
    return func.sum(case((condition, 1), else_=0))


def get_axis_critical_danger_profile(db: Session) -> Dict[str, Any]:
    """Return the critical/danger probability profile for the known risk axes."""
    expressions = [
        McpLlmAxisScore.axis_name.label("axis_name"),
        func.count().label("rows"),
        func.count(distinct(McpLlmAxisScore.server_id)).label("server_count"),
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
    ]

    for index, (_, lower, upper) in enumerate(_BANDS):
        expressions.append(
            _band_count_expression(lower, upper, final=index == len(_BANDS) - 1).label(
                f"band_{index}"
            )
        )

    rows = db.execute(select(*expressions).group_by(McpLlmAxisScore.axis_name)).all()

    axes = []
    unknown_axes = 0

    for row in rows:
        axis_name = row.axis_name
        if axis_name not in KNOWN_AXES:
            unknown_axes += 1
            continue

        bands = {
            label: int(getattr(row, f"band_{index}") or 0)
            for index, (label, _, _) in enumerate(_BANDS)
        }
        axes.append(
            {
                "axis_name": axis_name,
                "rows": int(row.rows or 0),
                "server_count": int(row.server_count or 0),
                "avg_p_top": float(row.avg_p_top) if row.avg_p_top is not None else None,
                "avg_p_critical": (
                    float(row.avg_p_critical)
                    if row.avg_p_critical is not None
                    else None
                ),
                "avg_p_danger": (
                    float(row.avg_p_danger)
                    if row.avg_p_danger is not None
                    else None
                ),
                "max_p_critical": (
                    float(row.max_p_critical)
                    if row.max_p_critical is not None
                    else None
                ),
                "max_p_danger": (
                    float(row.max_p_danger)
                    if row.max_p_danger is not None
                    else None
                ),
                "critical_ge_50": int(row.critical_ge_50 or 0),
                "escalated_rows": int(row.escalated_rows or 0),
                "critical_bands": bands,
            }
        )

    axes.sort(key=lambda item: item["axis_name"])
    return {
        "generated_at": datetime.now(timezone.utc),
        "axis_count": len(axes),
        "unknown_axes": unknown_axes,
        "axes": axes,
    }


def axis_critical_danger_profile(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the service name as the function name."""
    return get_axis_critical_danger_profile(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_app = FastAPI()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine)
    McpLlmAxisScore.__table__.create(engine)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-1",
                    axis_name="auth_strength",
                    model_version="test-model",
                    p_top=0.05,
                    p_critical=0.05,
                    p_danger=0.01,
                    escalated=False,
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-2",
                    axis_name="auth_strength",
                    model_version="test-model",
                    p_top=0.6,
                    p_critical=0.6,
                    p_danger=0.4,
                    escalated=False,
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-3",
                    axis_name="exploit_surface",
                    model_version="test-model",
                    p_top=0.9,
                    p_critical=0.9,
                    p_danger=0.8,
                    escalated=True,
                ),
            ]
        )
        session.commit()

        result = get_axis_critical_danger_profile(session)

    assert result["axis_count"] == 2
    axis_with_high_critical = next(
        axis for axis in result["axes"] if axis["max_p_critical"] == 0.9
    )
    assert axis_with_high_critical["critical_ge_50"] == 1
    assert sum(axis["escalated_rows"] for axis in result["axes"]) == 1
    assert all(axis["axis_name"] in KNOWN_AXES for axis in result["axes"])

    print("PASS")