"""Data and computation layer for risk-tier boundary sensitivity."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

EPSILON = 0.15
PERCENTILE_QUANTILES = (0.25, 0.50, 0.75, 0.90)


def _percentile(values: List[float], quantile: float) -> Optional[float]:
    """Return a linearly interpolated percentile using only plain Python."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    value = ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    return round(float(value), 6)


def _percentiles(values: List[float]) -> Dict[str, Optional[float]]:
    return {
        "p25": _percentile(values, PERCENTILE_QUANTILES[0]),
        "p50": _percentile(values, PERCENTILE_QUANTILES[1]),
        "p75": _percentile(values, PERCENTILE_QUANTILES[2]),
        "p90": _percentile(values, PERCENTILE_QUANTILES[3]),
    }


def _mean(values: List[int]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def _histogram(means: List[float]) -> List[Dict[str, Any]]:
    counts: Dict[float, int] = {}
    for mean in means:
        counts[mean] = counts.get(mean, 0) + 1

    histogram: List[Dict[str, Any]] = []
    for mean in sorted(counts):
        label_index: Any = int(mean) if mean.is_integer() else mean
        histogram.append({"label_index": label_index, "count": counts[mean]})
    return histogram


def _boundary_thresholds(label_indexes: List[int]) -> List[int]:
    if not label_indexes:
        return []
    return list(range(min(label_indexes), max(label_indexes) + 1))


def _boundary_counts(
    means: List[float], thresholds: List[int]
) -> List[Dict[str, Any]]:
    return [
        {
            "boundary_label_index": threshold,
            "within_epsilon": True,
            "count": sum(
                1 for mean in means if abs(mean - threshold) <= EPSILON
            ),
        }
        for threshold in thresholds
    ]


def build_risk_tier_boundary_sensitivity(db: Session) -> Dict[str, Any]:
    """Build the boundary-sensitivity report from persisted axis scores."""
    rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label_index,
            McpLlmAxisScore.p_top,
        ).order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.server_id,
        )
    ).all()

    axis_server_indexes: Dict[str, Dict[str, set[int]]] = {}
    axis_p_top: Dict[str, List[float]] = {}
    scored_servers: set[str] = set()
    all_label_indexes: List[int] = []

    for server_id, axis_name, label_index, p_top in rows:
        if server_id is None or axis_name is None:
            continue
        server_id = str(server_id)
        axis_name = str(axis_name)
        scored_servers.add(server_id)

        axis_p_top.setdefault(axis_name, [])
        if p_top is not None:
            axis_p_top[axis_name].append(float(p_top))

        if label_index is None:
            continue
        numeric_label_index = int(label_index)
        axis_server_indexes.setdefault(axis_name, {}).setdefault(
            server_id, set()
        ).add(numeric_label_index)
        all_label_indexes.append(numeric_label_index)

    thresholds = _boundary_thresholds(all_label_indexes)
    axis_means_by_server: Dict[str, Dict[str, float]] = {}

    for axis_name in sorted(axis_server_indexes):
        axis_means_by_server[axis_name] = {}
        for server_id, indexes in axis_server_indexes[axis_name].items():
            mean = _mean(sorted(indexes))
            if mean is not None:
                axis_means_by_server[axis_name][server_id] = mean

    server_axis_means: Dict[str, List[float]] = {}
    for axis_name, server_means in axis_means_by_server.items():
        for server_id, mean in server_means.items():
            server_axis_means.setdefault(server_id, []).append(mean)

    overall_means_by_server = {
        server_id: sum(means) / len(means)
        for server_id, means in server_axis_means.items()
        if means
    }

    axes: List[Dict[str, Any]] = []
    for axis_name in sorted(axis_server_indexes):
        server_means = axis_means_by_server.get(axis_name, {})
        axes.append(
            {
                "axis_name": axis_name,
                "servers": len(axis_server_indexes[axis_name]),
                "label_index_histogram": _histogram(list(server_means.values())),
                "boundary_counts": _boundary_counts(
                    list(server_means.values()), thresholds
                ),
                "p_top_percentiles": _percentiles(axis_p_top.get(axis_name, [])),
            }
        )

    overall_means = list(overall_means_by_server.values())
    axes.append(
        {
            "axis_name": "overall_risk",
            "servers": len(overall_means_by_server),
            "label_index_histogram": _histogram(overall_means),
            "boundary_counts": _boundary_counts(overall_means, thresholds),
            "p_top_percentiles": {
                "p25": None,
                "p50": None,
                "p75": None,
                "p90": None,
            },
        }
    )

    boundary_servers = sum(
        1
        for mean in overall_means
        if any(abs(mean - threshold) <= EPSILON for threshold in thresholds)
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "axes": axes,
        "totals": {
            "servers_scored": len(scored_servers),
            "boundary_servers": boundary_servers,
        },
    }


build_boundary_sensitivity_response = build_risk_tier_boundary_sensitivity
compute_risk_tier_boundary_sensitivity = build_risk_tier_boundary_sensitivity
get_risk_tier_boundary_sensitivity = build_risk_tier_boundary_sensitivity


if __name__ == "__main__":
    import uuid

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    McpLlmAxisScore.__table__.create(test_engine, checkfirst=True)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    that_app = FastAPI()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    seeded = [
        (1, 0.10),
        (2, 0.40),
        (2, 0.70),
        (3, 0.90),
    ]
    with test_session_factory() as session:
        for index, (label_index, p_top) in enumerate(seeded, start=1):
            session.add(
                McpLlmAxisScore(
                    id=str(uuid.uuid4()),
                    server_id=str(uuid.uuid4()),
                    axis_name="prompt_injection",
                    model_version="self-test-model",
                    label="medium",
                    label_index=label_index,
                    p_top=p_top,
                )
            )
        session.commit()

        report = build_risk_tier_boundary_sensitivity(session)
        seeded_axis = next(
            axis
            for axis in report["axes"]
            if axis["axis_name"] == "prompt_injection"
        )
        overall_axis = next(
            axis for axis in report["axes"] if axis["axis_name"] == "overall_risk"
        )

        assert report["totals"]["servers_scored"] == 4
        assert seeded_axis["servers"] == 4
        assert (
            sum(item["count"] for item in seeded_axis["label_index_histogram"])
            == len(seeded)
        )
        assert (
            sum(item["count"] for item in overall_axis["boundary_counts"])
            <= report["totals"]["servers_scored"]
        )
        assert seeded_axis["p_top_percentiles"]["p50"] == 0.55

    print("PASS")