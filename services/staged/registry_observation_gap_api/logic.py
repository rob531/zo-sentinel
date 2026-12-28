"""logic.py -- the service's data/computation layer for registry observation gaps."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = ("0-1d", "1-7d", "7-30d", "30d+")


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band(gap_days: float) -> str:
    if gap_days <= 1:
        return "0-1d"
    if gap_days <= 7:
        return "1-7d"
    if gap_days <= 30:
        return "7-30d"
    return "30d+"


def compute_observation_gap(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute observation-gap statistics from the real registry table."""
    if days < 0:
        raise ValueError("days must be non-negative")

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.first_seen,
            McpServerRegistry.last_seen,
            McpServerRegistry.last_scanned,
            McpServerRegistry.scan_count,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
        )
    ).all()

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    band_counts = {band: 0 for band in BANDS}
    stale_rows: List[Dict[str, Any]] = []
    never_rescanned = 0

    for row in rows:
        server_id, name, registry_source, first_seen, last_seen, last_scanned, scan_count, risk_tier, verdict = row

        if scan_count == 0:
            never_rescanned += 1

        first = _utc(first_seen)
        last = _utc(last_seen)
        if first is None or last is None:
            continue

        gap = max(0.0, (last - first).total_seconds() / 86400.0)
        band_counts[_band(gap)] += 1

        if last < cutoff:
            stale_rows.append(
                {
                    "server_id": server_id,
                    "name": name,
                    "registry_source": registry_source,
                    "first_seen": first_seen,
                    "last_seen": last_seen,
                    "gap_days": int(gap // 1),
                }
            )

    stale_rows.sort(key=lambda item: (_utc(item["last_seen"]) or now, item["server_id"]))

    return {
        "days": days,
        "total_servers": len(rows),
        "bands": [{"band": band, "count": band_counts[band]} for band in BANDS],
        "never_rescanned": never_rescanned,
        "stale_servers": len(stale_rows),
        "stalest": stale_rows,
    }


def observation_gap(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the service computation."""
    return compute_observation_gap(db, days)


def get_observation_gap(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the service computation."""
    return compute_observation_gap(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    McpServerRegistry.__table__.create(engine)
    session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpServerRegistry(
                server_id="fresh",
                name="Fresh Server",
                registry_source="test",
                first_seen=now - timedelta(hours=2),
                last_seen=now,
                scan_count=1,
            ),
            McpServerRegistry(
                server_id="stale",
                name="Stale Server",
                registry_source="test",
                first_seen=now - timedelta(days=10),
                last_seen=now - timedelta(days=10),
                scan_count=2,
            ),
            McpServerRegistry(
                server_id="never-rescanned",
                name="Never Rescanned Server",
                registry_source="test",
                first_seen=now - timedelta(hours=2),
                last_seen=now,
                scan_count=0,
            ),
        ]
    )
    session.commit()

    local_app = FastAPI()

    def override_get_session():
        yield session

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/observation-gap")
    def local_observation_gap(days: int = 30, db: Session = Depends(get_session)):
        return compute_observation_gap(db, days)

    result = compute_observation_gap(session, days=7)
    assert result["total_servers"] == 3
    assert result["never_rescanned"] == 1
    assert result["stale_servers"] == 1
    assert any(item["server_id"] == "stale" for item in result["stalest"])
    print("PASS")