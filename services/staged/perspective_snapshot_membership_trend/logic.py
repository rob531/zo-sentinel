"""logic.py -- perspective snapshot membership trend computation."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Perspective, PerspectiveSnapshot


def _membership_size(value: Any) -> int:
    """Return the number of members in a supported membership JSON value."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return 0

    if isinstance(value, list):
        return len(value)

    if isinstance(value, dict):
        total = 0
        for members in value.values():
            if isinstance(members, list):
                total += len(members)
        return total

    return 0


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def perspective_snapshot_membership_trend(db: Session) -> Dict[str, Any]:
    """Compute membership size statistics for every perspective."""
    snapshots = list(
        db.execute(
            select(PerspectiveSnapshot).order_by(
                PerspectiveSnapshot.perspective_id,
                PerspectiveSnapshot.taken_at,
                PerspectiveSnapshot.id,
            )
        ).scalars()
    )
    perspectives = list(
        db.execute(select(Perspective.id, Perspective.name)).all()
    )

    names: Dict[str, str] = {}
    for perspective_id, name in perspectives:
        names[str(perspective_id)] = name

    grouped: Dict[str, List[PerspectiveSnapshot]] = {}
    for snapshot in snapshots:
        key = str(snapshot.perspective_id)
        grouped.setdefault(key, []).append(snapshot)

    perspective_ids = set(names) | set(grouped)
    result: List[Dict[str, Any]] = []

    for perspective_id in sorted(perspective_ids):
        rows = grouped.get(perspective_id, [])
        sizes = [_membership_size(row.membership) for row in rows]
        latest_size = sizes[-1] if sizes else 0
        average_size = float(round(sum(sizes) / len(sizes), 2)) if sizes else 0.0

        result.append(
            {
                "perspective_id": perspective_id,
                "name": names.get(perspective_id),
                "snapshot_count": len(rows),
                "first_taken_at": _iso(rows[0].taken_at) if rows else None,
                "last_taken_at": _iso(rows[-1].taken_at) if rows else None,
                "latest_membership_size": int(latest_size),
                "avg_membership_size": average_size,
            }
        )

    return {
        "perspectives": result,
        "total_snapshots": len(snapshots),
    }


def snapshot_membership_trend(db: Session) -> Dict[str, Any]:
    """Alias for the perspective snapshot membership trend computation."""
    return perspective_snapshot_membership_trend(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(engine)
    PerspectiveSnapshot.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    def _identifier(column: Any, number: int) -> Any:
        python_type = getattr(column.type, "python_type", str)
        if python_type is int:
            return number
        if python_type.__name__ == "UUID":
            import uuid

            return uuid.UUID(int=number)
        return f"perspective-{number}"

    perspective_id = _identifier(Perspective.__table__.c.id, 1)
    second_perspective_id = _identifier(Perspective.__table__.c.id, 2)

    db.add(
        Perspective(
            id=perspective_id,
            name="First",
            created_by="test",
            facet_filters={},
        )
    )
    db.add(
        Perspective(
            id=second_perspective_id,
            name="Second",
            created_by="test",
            facet_filters={},
        )
    )

    snapshot_id = _identifier(PerspectiveSnapshot.__table__.c.id, 1)
    db.add(
        PerspectiveSnapshot(
            id=snapshot_id,
            perspective_id=perspective_id,
            taken_at=datetime(2024, 1, 1, 12, 0, 0),
            membership=["server-1"],
        )
    )
    snapshot_id = _identifier(PerspectiveSnapshot.__table__.c.id, 2)
    db.add(
        PerspectiveSnapshot(
            id=snapshot_id,
            perspective_id=perspective_id,
            taken_at=datetime(2024, 1, 2, 12, 0, 0),
            membership=["server-1", "server-2", "server-3"],
        )
    )
    snapshot_id = _identifier(PerspectiveSnapshot.__table__.c.id, 3)
    db.add(
        PerspectiveSnapshot(
            id=snapshot_id,
            perspective_id=second_perspective_id,
            taken_at=datetime(2024, 1, 3, 12, 0, 0),
            membership=["server-4", "server-5"],
        )
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/perspectives/snapshot-trend")
    def snapshot_trend_route(session: Session = Depends(get_session)):
        return perspective_snapshot_membership_trend(session)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/perspectives/snapshot-trend")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_snapshots"] == 3
    first = next(
        item
        for item in payload["perspectives"]
        if item["perspective_id"] == str(perspective_id)
    )
    assert first["snapshot_count"] == 2
    assert first["avg_membership_size"] == 2.0

    print("PASS")