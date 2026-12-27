"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import Column, DateTime, Float, JSON, MetaData, String, Table, Text
from sqlalchemy import cast, create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import FreshnessStat


def list_freshness_surfaces(db: Session, limit: int = 20) -> List[Dict[str, Any]]:
    """Return grouped freshness statistics without exposing payload contents."""
    statement = (
        select(
            FreshnessStat.surface,
            func.count(FreshnessStat.surface).label("stat_count"),
            func.max(FreshnessStat.computed_at).label("last_computed_at"),
            func.avg(FreshnessStat.compute_seconds).label("avg_compute_seconds"),
            func.length(cast(FreshnessStat.payload, Text)).label("payload_bytes"),
        )
        .group_by(FreshnessStat.surface)
        .order_by(func.max(FreshnessStat.computed_at).desc())
        .limit(limit)
    )
    rows = db.execute(statement).mappings().all()
    return [
        {
            "surface": row["surface"],
            "stat_count": int(row["stat_count"]),
            "last_computed_at": row["last_computed_at"],
            "avg_compute_seconds": row["avg_compute_seconds"],
            "payload_bytes": int(row["payload_bytes"]),
        }
        for row in rows
    ]


def get_freshness_surfaces(db: Session, limit: int = 20) -> List[Dict[str, Any]]:
    return list_freshness_surfaces(db, limit)


def get_surface_freshness(db: Session, limit: int = 20) -> List[Dict[str, Any]]:
    return list_freshness_surfaces(db, limit)


def freshness_surface_stats(db: Session, limit: int = 20) -> List[Dict[str, Any]]:
    return list_freshness_surfaces(db, limit)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    Table(
        "freshness_stats",
        metadata,
        Column("surface", String, nullable=False),
        Column("payload", JSON, nullable=False),
        Column("computed_at", DateTime(timezone=True), nullable=False),
        Column("compute_seconds", Float),
    )
    metadata.create_all(engine)

    now = datetime.now(timezone.utc)
    first_session = Session(engine)
    first_session.add(
        FreshnessStat(
            surface="known",
            payload={"value": 1},
            computed_at=now,
            compute_seconds=1.0,
        )
    )
    first_session.commit()
    first_session.close()

    second_session = Session(engine)
    second_session.add(
        FreshnessStat(
            surface="known",
            payload={"value": 2},
            computed_at=now,
            compute_seconds=2.0,
        )
    )
    second_session.add(
        FreshnessStat(
            surface="other",
            payload={"value": 3},
            computed_at=now,
            compute_seconds=3.0,
        )
    )
    second_session.commit()

    that_app = FastAPI()

    def override_get_session():
        session = Session(engine)
        try:
            yield session
        finally:
            session.close()

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/freshness/surfaces")
    def surfaces(limit: int = 20, db: Session = Depends(get_session)):
        rows = list_freshness_surfaces(db, limit)
        return {"limit": limit, "count": len(rows), "surfaces": rows}

    from starlette.testclient import TestClient

    response = TestClient(that_app).get("/api/freshness/surfaces")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert any(row["surface"] == "known" and row["stat_count"] == 2 for row in body["surfaces"])
    assert all(isinstance(row["payload_bytes"], int) and row["payload_bytes"] > 0 for row in body["surfaces"])

    second_session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()