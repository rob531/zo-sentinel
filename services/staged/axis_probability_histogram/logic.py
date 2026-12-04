"""logic.py -- axis probability histogram and per-server detail computation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


BUCKET_COUNT = 10
BUCKET_WIDTH = 0.1


def _bucket_label(index: int) -> str:
    start = index * BUCKET_WIDTH
    end = (index + 1) * BUCKET_WIDTH
    return f"{start:.1f}-{end:.1f}"


def _empty_result(axis: str, days: int) -> Dict[str, Any]:
    return {
        "axis": axis,
        "days": days,
        "buckets": [{"bucket": _bucket_label(i), "count": 0} for i in range(BUCKET_COUNT)],
        "total": 0,
        "mean_p_top": 0.0,
        "max_p_top": 0.0,
        "servers": [],
    }


def get_axis_probability_histogram(
    db: Session,
    axis: str = "auth_strength",
    days: int = 14,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return the fixed-bin p_top histogram and per-server details for an axis."""
    axis = str(axis)
    days = max(0, int(days))
    limit = max(0, int(limit))

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.p_critical,
            McpLlmAxisScore.label,
            McpLlmAxisScore.scored_at,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
        .where(
            McpLlmAxisScore.axis_name == axis,
            McpLlmAxisScore.scored_at >= cutoff,
        )
        .order_by(McpLlmAxisScore.scored_at.desc())
    ).all()

    if not rows:
        return _empty_result(axis, days)

    bucket_counts = [0] * BUCKET_COUNT
    p_top_values: List[float] = []
    label_p_critical_max: Dict[str, float] = {}
    server_details: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        p_top = None if row.p_top is None else float(row.p_top)
        if p_top is not None:
            p_top_values.append(p_top)
            bucket_index = min(max(int(p_top / BUCKET_WIDTH), 0), BUCKET_COUNT - 1)
            bucket_counts[bucket_index] += 1

        p_critical = 0.0 if row.p_critical is None else float(row.p_critical)
        label = row.label or ""
        label_p_critical_max[label] = max(
            label_p_critical_max.get(label, 0.0), p_critical
        )

        server_id = str(row.server_id)
        if server_id not in server_details:
            server_details[server_id] = {
                "server_id": server_id,
                "name": row.name or "",
                "risk_tier": row.risk_tier or "unknown",
                "p_top": 0.0 if p_top is None else p_top,
                "p_critical": p_critical,
                "scored_at": row.scored_at.isoformat() if row.scored_at else "",
            }
        else:
            existing = server_details[server_id]
            existing["p_critical"] = max(existing["p_critical"], p_critical)

    servers = list(server_details.values())
    servers.sort(key=lambda item: (-float(item["p_top"]), item["server_id"]))
    if limit:
        servers = servers[:limit]

    mean_p_top = sum(p_top_values) / len(p_top_values) if p_top_values else 0.0
    max_p_top = max(p_top_values) if p_top_values else 0.0

    return {
        "axis": axis,
        "days": days,
        "buckets": [
            {"bucket": _bucket_label(i), "count": int(bucket_counts[i])}
            for i in range(BUCKET_COUNT)
        ],
        "total": len(rows),
        "mean_p_top": float(mean_p_top),
        "max_p_top": float(max_p_top),
        "servers": servers,
    }


def axis_probability_histogram(
    db: Session,
    axis: str = "auth_strength",
    days: int = 14,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility alias for the service logic."""
    return get_axis_probability_histogram(db, axis=axis, days=days, limit=limit)


def get_probability_histogram(
    db: Session,
    axis: str = "auth_strength",
    days: int = 14,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility alias for the service logic."""
    return get_axis_probability_histogram(db, axis=axis, days=days, limit=limit)


def _self_test() -> None:
    from datetime import timezone

    engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="server-a", name="Server A", risk_tier="high"),
                McpServerRegistry(server_id="server-b", name="Server B", risk_tier="medium"),
                McpServerRegistry(server_id="server-c", name="Server C", risk_tier="low"),
            ]
        )
        db.flush()
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="auth_strength",
                    label="weak",
                    p_top=0.05,
                    probs=[0.05, 0.95],
                    p_critical=0.7,
                    p_danger=0.2,
                    model_version="test",
                    server_id="server-a",
                    scored_at=now,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="auth_strength",
                    label="weak",
                    p_top=0.35,
                    probs=[0.35, 0.65],
                    p_critical=0.8,
                    p_danger=0.1,
                    model_version="test",
                    server_id="server-b",
                    scored_at=now - timedelta(days=1),
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="auth_strength",
                    label="weak",
                    p_top=0.85,
                    probs=[0.85, 0.15],
                    p_critical=0.9,
                    p_danger=0.05,
                    model_version="test",
                    server_id="server-c",
                    scored_at=now - timedelta(days=1),
                ),
            ]
        )
        db.commit()

        app = FastAPI()
        app.dependency_overrides[get_session] = lambda: db

        result = get_axis_probability_histogram(
            db, axis="auth_strength", days=14, limit=50
        )
        assert result["total"] == 3
        assert len(result["buckets"]) == 10
        assert result["buckets"][0]["count"] == 1
        assert all("p_top" in server and "risk_tier" in server for server in result["servers"])
        assert len(result["servers"]) == 3

    print("PASS")


if __name__ == "__main__":
    _self_test()