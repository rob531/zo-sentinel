"""logic.py -- the service's data/computation layer for p-critical band rollups."""
from __future__ import annotations

from typing import Dict, List

from fastapi import Depends
from sqlalchemy import select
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

BANDS = (
    ("0.0-0.1", 0.0, 0.1),
    ("0.1-0.25", 0.1, 0.25),
    ("0.25-0.5", 0.25, 0.5),
    ("0.5-0.75", 0.5, 0.75),
    ("0.75-1.0", 0.75, 1.0),
)


def _band_index(value: float) -> int:
    if value < 0.0 or value > 1.0:
        return -1
    if value < 0.1:
        return 0
    if value < 0.25:
        return 1
    if value < 0.5:
        return 2
    if value < 0.75:
        return 3
    return 4


def axis_scores_p_critical_band_rollup(db: Session) -> Dict[str, object]:
    """Return fixed p-critical band counts and per-axis aggregates."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.p_critical,
            McpLlmAxisScore.escalated,
        ).where(McpLlmAxisScore.axis_name.in_(AXIS_NAMES))
    ).all()

    values: Dict[str, List[float]] = {axis: [] for axis in AXIS_NAMES}
    counts: Dict[str, List[int]] = {axis: [0] * len(BANDS) for axis in AXIS_NAMES}
    escalated: Dict[str, int] = {axis: 0 for axis in AXIS_NAMES}

    for axis_name, p_critical, was_escalated in rows:
        if p_critical is not None:
            value = float(p_critical)
            values[axis_name].append(value)
            index = _band_index(value)
            if index >= 0:
                counts[axis_name][index] += 1
        if was_escalated:
            escalated[axis_name] += 1

    axes: Dict[str, object] = {}
    for axis_name in AXIS_NAMES:
        axis_values = values[axis_name]
        axes[axis_name] = {
            "bands": [
                {
                    "band": label,
                    "min": minimum,
                    "max": maximum,
                    "count": counts[axis_name][index],
                }
                for index, (label, minimum, maximum) in enumerate(BANDS)
            ],
            "mean_p_critical": (
                sum(axis_values) / len(axis_values) if axis_values else 0.0
            ),
            "max_p_critical": max(axis_values) if axis_values else 0.0,
            "escalated_count": escalated[axis_name],
        }

    return {"axes": axes, "total_rows": len(rows)}


def get_axis_scores_p_critical_band_rollup(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """FastAPI dependency wrapper around the real app DB session."""
    return axis_scores_p_critical_band_rollup(db)


def get_axis_scores_p_critical_bands(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Compatibility name for the p-critical band rollup dependency."""
    return axis_scores_p_critical_band_rollup(db)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    test_session = sessionmaker(bind=test_engine)()

    test_session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name="auth_strength",
                model_version="test",
                p_critical=0.05,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-2",
                axis_name="auth_strength",
                model_version="test",
                p_critical=0.3,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-3",
                axis_name="capability_breadth",
                model_version="test",
                p_critical=0.9,
                escalated=False,
            ),
        ]
    )
    test_session.commit()

    result = axis_scores_p_critical_band_rollup(test_session)
    assert result["total_rows"] == 3
    assert "auth_strength" in result["axes"]
    assert "capability_breadth" in result["axes"]
    assert result["axes"]["auth_strength"]["bands"][0]["count"] == 1
    assert result["axes"]["auth_strength"]["bands"][2]["count"] == 1
    assert result["axes"]["capability_breadth"]["bands"][4]["count"] == 1
    assert result["axes"]["auth_strength"]["escalated_count"] == 0
    assert result["axes"]["capability_breadth"]["escalated_count"] == 0
    print("PASS")
    test_session.close()
    test_engine.dispose()