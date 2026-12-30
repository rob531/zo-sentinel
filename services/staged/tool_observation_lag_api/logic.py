"""Observation lag computation for the tool inventory."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


_BANDS = ("0-1d", "2-7d", "8-30d", "31d+")


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return None


def _lag_days(oldest: Any, newest: Any) -> int:
    old = _as_datetime(oldest)
    new = _as_datetime(newest)
    if old is None or new is None:
        return 0
    return max(0, int((new - old).total_seconds() // 86400))


def _band_for_lag(lag_days: int) -> str:
    if lag_days <= 1:
        return _BANDS[0]
    if lag_days <= 7:
        return _BANDS[1]
    if lag_days <= 30:
        return _BANDS[2]
    return _BANDS[3]


def observation_lag(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute inventory age bands across servers from real snapshots."""
    days = max(0, int(days))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            func.min(McpToolListSnapshot.observed_at),
            func.max(McpToolListSnapshot.observed_at),
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
        )
        .where(McpToolListSnapshot.observed_at.is_not(None))
        .where(McpToolListSnapshot.observed_at >= cutoff)
        .group_by(McpToolListSnapshot.server_id)
    ).all()

    server_lags: List[Dict[str, Any]] = []
    for server_id, oldest, newest, tool_count in rows:
        lag_days = _lag_days(oldest, newest)
        server_lags.append(
            {
                "server_id": server_id,
                "lag_days": lag_days,
                "tools": int(tool_count or 0),
                "band": _band_for_lag(lag_days),
            }
        )

    counts = {band: 0 for band in _BANDS}
    for server in server_lags:
        counts[server["band"]] += 1

    server_lags.sort(key=lambda item: (-item["lag_days"], str(item["server_id"])))
    stale = [server for server in server_lags if server["lag_days"] > 0]

    return {
        "days": days,
        "bands": [{"band": band, "servers": counts[band]} for band in _BANDS],
        "total_servers": len(server_lags),
        "worst_lag_days": max((server["lag_days"] for server in server_lags), default=0),
        "stale_server_sample": [
            {
                "server_id": server["server_id"],
                "lag_days": server["lag_days"],
                "tools": server["tools"],
            }
            for server in stale
        ],
    }


def get_observation_lag(db: Session = Depends(get_session), days: int = 30) -> Dict[str, Any]:
    """FastAPI dependency wrapper for the observation-lag computation."""
    return observation_lag(db, days)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    db = Session(engine)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    snapshots = [
        McpToolListSnapshot(
            id=1,
            server_id="server-a",
            read_date=date.today(),
            tool_name="search",
            observed_at=now - timedelta(days=10),
        ),
        McpToolListSnapshot(
            id=2,
            server_id="server-a",
            read_date=date.today(),
            tool_name="fetch",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=3,
            server_id="server-a",
            read_date=date.today(),
            tool_name="summarize",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=4,
            server_id="server-b",
            read_date=date.today(),
            tool_name="search",
            observed_at=now,
        ),
    ]
    db.add_all(snapshots)
    db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/tools/observation-lag")
    def endpoint(days: int = 30, session: Session = Depends(get_session)):
        return observation_lag(session, days)

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/tools/observation-lag?days=30")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 2
    assert len(payload["bands"]) == 4
    assert payload["worst_lag_days"] == 10
    assert any(
        item["server_id"] == "server-a" and item["band"] == "8-30d"
        for item in server_lags_for_test(payload)
    )
    print("PASS")


def server_lags_for_test(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Expose the computed sample with band labels for the self-test."""
    return [
        dict(item, band=_band_for_lag(int(item["lag_days"])))
        for item in payload.get("stale_server_sample", [])
    ]


if __name__ == "__main__":
    _self_test()