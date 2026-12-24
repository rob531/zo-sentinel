"""logic.py -- freshness surface profiling logic over the real application models."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _age_expression(db: Session):
    """Build a database-side age expression for the active SQL dialect."""
    if db.get_bind().dialect.name == "sqlite":
        return (
            func.julianday(func.current_timestamp())
            - func.julianday(FreshnessStat.computed_at)
        ) * 86400.0

    return func.extract(
        "epoch",
        func.now() - FreshnessStat.computed_at,
    )


def fetch_surface_profiles(db: Session) -> list[dict[str, Any]]:
    """Fetch freshness statistics and calculate their age in the database."""
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
            _age_expression(db).label("age_seconds"),
        ).order_by(FreshnessStat.surface.asc())
    ).mappings().all()
    return [dict(row) for row in rows]


def get_surface_profiles(db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """FastAPI dependency returning raw freshness-statistic rows."""
    return fetch_surface_profiles(db)


def load_surface_profiles(rows: list[dict]) -> dict:
    """Map database rows to the freshness surface-profile response."""
    surfaces = []

    for row in sorted(rows, key=lambda item: str(item.get("surface") or "")):
        payload = row.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except (TypeError, ValueError):
                payload = None

        payload_keys = sorted(str(key) for key in payload) if isinstance(payload, dict) else []
        computed_at = row.get("computed_at")
        if isinstance(computed_at, datetime):
            computed_at = computed_at.isoformat()

        surfaces.append(
            {
                "surface": str(row.get("surface") or ""),
                "computed_at": computed_at,
                "compute_seconds": float(row.get("compute_seconds") or 0.0),
                "payload_keys": payload_keys,
                "age_seconds": int(row.get("age_seconds") or 0),
            }
        )

    return {"surfaces": surfaces, "count": len(surfaces)}


if __name__ == "__main__":
    result = load_surface_profiles(
        [
            {
                "surface": "example",
                "payload": {"b": 2, "a": 1},
                "computed_at": datetime(2024, 1, 1, 0, 0, 0),
                "compute_seconds": 1.5,
                "age_seconds": 10,
            }
        ]
    )
    assert result["count"] == 1
    assert result["surfaces"][0]["payload_keys"] == ["a", "b"]
    assert result["surfaces"][0]["age_seconds"] == 10
    print("PASS")