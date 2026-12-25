"""Logic for registry last-seen age reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = [
    "0-1h",
    "1-6h",
    "6-24h",
    "1-3d",
    "3-7d",
    "7-30d",
    "30d+",
    "never",
]

_HOUR = 3600
_DAY = 24 * _HOUR
_MONTH_30_DAYS = 30 * _DAY


def _bucket_for_age(age_seconds: float) -> str:
    if age_seconds < _HOUR:
        return "0-1h"
    if age_seconds < 6 * _HOUR:
        return "1-6h"
    if age_seconds < _DAY:
        return "6-24h"
    if age_seconds < 3 * _DAY:
        return "1-3d"
    if age_seconds < 7 * _DAY:
        return "3-7d"
    if age_seconds < _MONTH_30_DAYS:
        return "7-30d"
    return "30d+"


def _as_utc(value: datetime, now: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _python_buckets(
    db: Session, now: datetime
) -> List[tuple[str, Optional[str]]]:
    rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.last_seen)
    ).all()

    result: List[tuple[str, Optional[str]]] = []
    for server_id, last_seen in rows:
        if last_seen is None:
            result.append((server_id, "never"))
            continue
        age = max(0.0, (now - _as_utc(last_seen, now)).total_seconds())
        result.append((server_id, _bucket_for_age(age)))
    return result


def _postgres_buckets(
    db: Session
) -> List[tuple[str, str]]:
    age_seconds = func.extract(
        "epoch", func.now() - McpServerRegistry.last_seen
    )
    bucket = case(
        (McpServerRegistry.last_seen.is_(None), "never"),
        (age_seconds < _HOUR, "0-1h"),
        (age_seconds < 6 * _HOUR, "1-6h"),
        (age_seconds < _DAY, "6-24h"),
        (age_seconds < 3 * _DAY, "1-3d"),
        (age_seconds < 7 * _DAY, "3-7d"),
        (age_seconds < _MONTH_30_DAYS, "7-30d"),
        else_="30d+",
    )
    rows = db.execute(
        select(McpServerRegistry.server_id, bucket).order_by(McpServerRegistry.server_id)
    ).all()
    return [(server_id, label) for server_id, label in rows]


def _is_sqlite(db: Session) -> bool:
    try:
        return db.get_bind().dialect.name == "sqlite"
    except Exception:
        return True


def get_last_seen_age(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Return registry rows bucketed by the age of their last sighting."""
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    if _is_sqlite(db):
        bucketed = _python_buckets(db, now)
    else:
        bucketed = _postgres_buckets(db)

    counts = {label: 0 for label in BANDS}
    stale_servers: List[str] = []
    for server_id, label in bucketed:
        counts[label] += 1
        if label in ("30d+", "never"):
            stale_servers.append(server_id)

    total = len(bucketed)
    bands = [
        {
            "label": label,
            "count": counts[label],
            "pct": round((counts[label] / total) * 100, 2) if total else 0.0,
        }
        for label in BANDS
    ]

    return {
        "total": total,
        "bands": bands,
        "stale_servers": sorted(stale_servers),
        "generated_at": now.isoformat(),
    }


def get_registry_last_seen_age(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility name for the registry last-seen age computation."""
    return get_last_seen_age(db, now=now)


def compute_last_seen_age(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Compatibility name for callers that use a computation-style name."""
    return get_last_seen_age(db, now=now)


def _self_test() -> None:
    from fastapi import FastAPI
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
    db = TestingSession()

    now = datetime.now(timezone.utc)
    db.add_all(
        [
            McpServerRegistry(
                server_id="never-seen",
                last_seen=None,
            ),
            McpServerRegistry(
                server_id="recent",
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="old",
                last_seen=now.replace(year=now.year - 1),
            ),
        ]
    )
    db.commit()

    local_app = FastAPI()

    @local_app.get("/api/profile/registry-last-seen-age")
    def registry_last_seen_age() -> Dict[str, Any]:
        return get_last_seen_age(db)

    def override_get_session():
        yield db

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/profile/registry-last-seen-age")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        never_band = next(band for band in payload["bands"] if band["label"] == "never")
        assert never_band["count"] == 1

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()