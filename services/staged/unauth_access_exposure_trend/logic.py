"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real app database and exposes a read-only daily trend for
unauthenticated MCP access.  The local SQLite database exists only in the
``__main__`` self-test; production access is always through ``app.db``.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


class ExposureBucket(BaseModel):
    date: str
    open: int
    closed: int
    unknown: int
    total: int


class ExposureTotals(BaseModel):
    open: int
    closed: int
    unknown: int
    total: int
    servers_with_exposure: int


class ExposureTrendResponse(BaseModel):
    days: int
    source: Optional[str]
    series: List[ExposureBucket]
    totals: ExposureTotals


router = APIRouter(prefix="/api", tags=["unauth-access"])


def _classify(unauth_access: Optional[str]) -> str:
    """Classify an access value using the service's documented precedence."""
    if unauth_access is None:
        return "unknown"

    value = str(unauth_access).lower()
    if any(token in value for token in ("yes", "true", "unauth", "none")):
        return "open"
    if any(token in value for token in ("no", "false", "auth")):
        return "closed"
    return "unknown"


def _window(days: int) -> tuple[datetime, datetime]:
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=days - 1)
    start = datetime.combine(start_date, time.min)
    end = datetime.combine(today + timedelta(days=1), time.min)
    return start, end


def get_exposure_trend(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Return distinct-server exposure counts grouped by UTC calendar day."""
    days = max(1, min(int(days), 365))
    start, end = _window(days)

    statement = select(
        func.date(McpUnauthAccess.updated_at).label("bucket_date"),
        McpUnauthAccess.server_id,
        McpUnauthAccess.unauth_access,
    ).where(
        McpUnauthAccess.updated_at >= start,
        McpUnauthAccess.updated_at < end,
    )
    if source is not None:
        statement = statement.where(McpUnauthAccess.source == source)

    rows = db.execute(statement).all()

    daily: Dict[str, Dict[str, set]] = {}
    totals: Dict[str, set] = {
        "open": set(),
        "closed": set(),
        "unknown": set(),
        "total": set(),
    }

    for bucket_date, server_id, unauth_access in rows:
        if bucket_date is None:
            continue

        date_text = (
            bucket_date.isoformat()
            if hasattr(bucket_date, "isoformat")
            else str(bucket_date)
        )
        if len(date_text) >= 10:
            date_text = date_text[:10]

        state = _classify(unauth_access)
        bucket = daily.setdefault(
            date_text,
            {"open": set(), "closed": set(), "unknown": set(), "total": set()},
        )
        bucket[state].add(server_id)
        bucket["total"].add(server_id)

        totals[state].add(server_id)
        totals["total"].add(server_id)

    series = [
        {
            "date": date_text,
            "open": len(daily[date_text]["open"]),
            "closed": len(daily[date_text]["closed"]),
            "unknown": len(daily[date_text]["unknown"]),
            "total": len(daily[date_text]["total"]),
        }
        for date_text in sorted(daily)
    ]

    return {
        "days": days,
        "source": source,
        "series": series,
        "totals": {
            "open": len(totals["open"]),
            "closed": len(totals["closed"]),
            "unknown": len(totals["unknown"]),
            "total": len(totals["total"]),
            "servers_with_exposure": len(totals["open"]),
        },
    }


@router.get("/unauth/exposure-trend", response_model=ExposureTrendResponse)
def exposure_trend(
    days: int = Query(default=30, description="Number of calendar days to inspect"),
    source: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Expose the current and historical unauthenticated-access exposure."""
    return get_exposure_trend(db=db, days=days, source=source)


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session.add_all(
        [
            McpUnauthAccess(
                server_id="server-open",
                source="test",
                unauth_access="yes",
                updated_at=now,
                url="http://open",
            ),
            McpUnauthAccess(
                server_id="server-closed",
                source="test",
                unauth_access="no",
                updated_at=now - timedelta(days=1),
                url="http://closed",
            ),
            McpUnauthAccess(
                server_id="server-unknown",
                source="test",
                unauth_access="unclear",
                updated_at=now,
                url="http://unknown",
            ),
        ]
    )
    session.commit()
    session.close()

    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        test_session = SessionLocal()
        try:
            yield test_session
        finally:
            test_session.close()

    test_app.dependency_overrides[get_session] = override_get_session
    client = TestClient(test_app)
    response = client.get("/api/unauth/exposure-trend", params={"days": 30})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["series"]) >= 2, payload
    assert any(point["open"] == 1 for point in payload["series"]), payload
    assert payload["totals"]["open"] == 1, payload

    client.close()
    engine.dispose()


if __name__ == "__main__":
    _self_test()
    print("PASS")