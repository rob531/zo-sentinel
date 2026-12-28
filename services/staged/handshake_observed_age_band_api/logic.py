"""logic.py -- observed handshake age-band computation over the real app data layer."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


_BANDS = ("0-1d", "2-7d", "8-30d", "31-90d", "over-90d")


def _as_utc(value: datetime) -> datetime:
    """Normalise database timestamps to UTC for consistent age calculations."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band_for_age_days(age_days: int) -> str:
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "2-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return "over-90d"


def observed_age_band(db: Session) -> Dict[str, object]:
    """Return handshake counts by observation age, total, distinct servers, and newest time."""
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(McpHandshakeReading.observed_at, McpHandshakeReading.server_id)
    ).all()

    counts = {band: 0 for band in _BANDS}
    servers = set()
    newest: Optional[datetime] = None

    for observed_at, server_id in rows:
        if observed_at is None:
            continue

        observed_utc = _as_utc(observed_at)
        age_days = max(0, (now - observed_utc).days)
        counts[_band_for_age_days(age_days)] += 1
        servers.add(server_id)

        if newest is None or observed_utc > _as_utc(newest):
            newest = observed_at

    return {
        "bands": [{"band": band, "count": counts[band]} for band in _BANDS],
        "total": len(rows),
        "servers": len(servers),
        "newest_observed_at": newest,
    }


def get_observed_age_band(db: Session) -> Dict[str, object]:
    """Compatibility entry point for the observed-age-band route."""
    return observed_age_band(db)


def observed_age_bands(db: Session) -> Dict[str, object]:
    """Compatibility entry point for callers using the plural function name."""
    return observed_age_band(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    test_app = FastAPI()

    @test_app.get("/api/handshake/observed-age-band")
    def test_route(db: Session = Depends(get_session)):
        return observed_age_band(db)

    def override_get_session():
        yield session

    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    for offset, server_id in (
        (1, "server-1"),
        (5, "server-2"),
        (40, "server-3"),
        (200, "server-4"),
    ):
        session.add(
            McpHandshakeReading(
                observed_at=now - timedelta(days=offset),
                read_date=(now - timedelta(days=offset)).date(),
                server_id=server_id,
            )
        )
    session.commit()

    result = observed_age_band(session)
    assert result["total"] == 4
    assert result["bands"][0] == {"band": "0-1d", "count": 1}
    assert result["bands"][-1] == {"band": "over-90d", "count": 1}
    print("PASS")