"""Data and computation layer for API key creation-age distribution."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiKey


_BANDS = ("0-7", "8-30", "31-90", "91-365", "365+")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_band(age_days: int) -> str:
    age_days = max(0, age_days)
    if age_days <= 7:
        return "0-7"
    if age_days <= 30:
        return "8-30"
    if age_days <= 90:
        return "31-90"
    if age_days <= 365:
        return "91-365"
    return "365+"


def get_age_distribution(db: Session) -> Dict[str, Any]:
    """Return the creation-age distribution without selecting key material."""
    rows = db.execute(select(ApiKey.created_at, ApiKey.label)).all()
    now = datetime.now(timezone.utc)
    counts = {band: 0 for band in _BANDS}
    unlabeled = 0
    timestamps: list[datetime] = []

    for created_at, label in rows:
        created = _utc(created_at)
        timestamps.append(created)
        age_days = int((now - created).total_seconds() // 86400)
        counts[_age_band(age_days)] += 1
        if label is None or not str(label).strip():
            unlabeled += 1

    oldest = min(timestamps).isoformat().replace("+00:00", "Z") if timestamps else None
    newest = max(timestamps).isoformat().replace("+00:00", "Z") if timestamps else None

    return {
        "total": len(rows),
        "bands": [{"band": band, "count": counts[band]} for band in _BANDS],
        "oldest_created_at": oldest,
        "newest_created_at": newest,
        "unlabeled": unlabeled,
    }


get_api_key_age_distribution = get_age_distribution
compute_age_distribution = get_age_distribution
api_key_creation_age_distribution = get_age_distribution


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ApiKey.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    now = datetime.now(timezone.utc)
    for key_id, age_days, label in (
        (1, 1, "recent"),
        (2, 15, "weekly"),
        (3, 60, "monthly"),
        (4, 400, ""),
    ):
        db.add(
            ApiKey(
                id=key_id,
                org_id=1,
                key_hash=f"self-test-hash-{key_id}",
                label=label,
                created_at=now - __import__("datetime").timedelta(days=age_days),
            )
        )
    db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/keys/age-distribution")
    def age_distribution(session: Session = Depends(get_session)):
        return get_age_distribution(session)

    response = TestClient(test_app).get("/api/keys/age-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["bands"]
    assert sum(band["count"] for band in payload["bands"]) == payload["total"]
    assert "key_hash" not in payload
    print("PASS")