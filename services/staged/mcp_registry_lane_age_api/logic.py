"""Logic for registry lane-age metrics."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _to_naive_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    return None


def _age_days(first_seen: Any, last_seen: Any) -> Optional[float]:
    first = _to_naive_datetime(first_seen)
    last = _to_naive_datetime(last_seen)
    if first is None or last is None:
        return None
    return max(0.0, (last - first).total_seconds() / 86400.0)


def get_lane_age(db: Session, stale_days: int = 30) -> Dict[str, Any]:
    """Return registry lane-age metrics grouped by registry source."""
    rows = db.execute(select(McpServerRegistry)).scalars().all()
    cutoff = datetime.utcnow() - timedelta(days=max(0, int(stale_days)))

    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        source = row.registry_source or "unknown"
        bucket = grouped.setdefault(
            source,
            {
                "registry_source": source,
                "servers": 0,
                "ages": [],
                "max_age_days": 0.0,
                "never_scanned": 0,
                "stale": 0,
            },
        )
        bucket["servers"] += 1

        age = _age_days(row.first_seen, row.last_seen)
        if age is not None:
            bucket["ages"].append(age)
            bucket["max_age_days"] = max(bucket["max_age_days"], age)

        if row.last_scanned is None:
            bucket["never_scanned"] += 1
        else:
            scanned = _to_naive_datetime(row.last_scanned)
            if scanned is not None and scanned < cutoff:
                bucket["stale"] += 1

    by_source: List[Dict[str, Any]] = []
    for source in sorted(grouped):
        bucket = grouped[source]
        ages = bucket["ages"]
        by_source.append(
            {
                "registry_source": source,
                "servers": int(bucket["servers"]),
                "avg_age_days": (sum(ages) / len(ages)) if ages else 0.0,
                "max_age_days": float(bucket["max_age_days"]),
                "never_scanned": int(bucket["never_scanned"]),
                "stale": int(bucket["stale"]),
            }
        )

    return {"total": len(rows), "by_source": by_source}


def lane_age_summary(db: Session, stale_days: int = 30) -> Dict[str, Any]:
    """Alias for :func:`get_lane_age`."""
    return get_lane_age(db, stale_days)


def compute_lane_age(db: Session, stale_days: int = 30) -> Dict[str, Any]:
    """Alias for :func:`get_lane_age`."""
    return get_lane_age(db, stale_days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    TestingSession = sessionmaker(bind=engine)

    local_app = FastAPI()

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/lane-age")
    def lane_age_endpoint(
        stale_days: int = 30,
        db: Session = Depends(get_session),
    ):
        return get_lane_age(db, stale_days)

    now = datetime.utcnow()
    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="seed-1",
                    name="Seed One",
                    registry_source="seeded",
                    first_seen=now - timedelta(days=20),
                    last_seen=now - timedelta(days=10),
                    last_scanned=now - timedelta(days=40),
                ),
                McpServerRegistry(
                    server_id="seed-2",
                    name="Seed Two",
                    registry_source="seeded",
                    first_seen=now - timedelta(days=5),
                    last_seen=now,
                    last_scanned=None,
                ),
                McpServerRegistry(
                    server_id="other-1",
                    name="Other One",
                    registry_source="other",
                    first_seen=now - timedelta(days=15),
                    last_seen=now - timedelta(days=2),
                    last_scanned=now - timedelta(days=1),
                ),
            ]
        )
        session.commit()

    response = TestClient(local_app).get("/api/registry/lane-age")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert len(payload["by_source"]) == 2
    seeded = next(
        item for item in payload["by_source"] if item["registry_source"] == "seeded"
    )
    other = next(
        item for item in payload["by_source"] if item["registry_source"] == "other"
    )
    assert seeded["never_scanned"] == 1
    assert other["servers"] == 1
    print("PASS")
    engine.dispose()