"""logic.py -- the service's data/computation layer (one concern, one file).

Reads tool-list snapshots from the real application database, expands the
JSON parameter-name arrays, and aggregates parameter coverage.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _iso_date(value: Any) -> Optional[str]:
    """Return an ISO calendar date for a date, datetime, or ISO value."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            return text[:10]
    return None


def _param_names(value: Any) -> List[str]:
    """Normalize a JSON parameter-name value into a list of names."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    if not isinstance(value, (list, tuple, set)):
        return []
    return [item for item in value if isinstance(item, str) and item]


def get_param_name_coverage(db: Session, limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """Return the most common parameter names in tool-list snapshots."""
    try:
        requested_limit = int(limit)
    except (TypeError, ValueError):
        requested_limit = DEFAULT_LIMIT
    requested_limit = max(1, min(requested_limit, MAX_LIMIT))

    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    counts: Dict[str, int] = {}
    servers: Dict[str, set] = {}
    last_seen: Dict[str, str] = {}

    for server_id, param_names, read_date, observed_at in rows:
        names = _param_names(param_names)
        seen_at = _iso_date(observed_at) or _iso_date(read_date)
        for name in names:
            counts[name] = counts.get(name, 0) + 1
            servers.setdefault(name, set()).add(server_id)
            if seen_at is not None:
                previous = last_seen.get(name)
                if previous is None or seen_at > previous:
                    last_seen[name] = seen_at

    ordered = sorted(
        counts,
        key=lambda name: (-counts[name], -len(servers[name]), name),
    )

    names_out = [
        {
            "param_name": name,
            "server_count": len(servers[name]),
            "snapshot_count": counts[name],
            "last_seen": last_seen.get(name, ""),
        }
        for name in ordered[:requested_limit]
    ]

    return {
        "total_param_names": len(counts),
        "names": names_out,
    }


# Keep a concise service-oriented alias for callers that prefer it.
param_name_coverage = get_param_name_coverage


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
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    seed_rows = [
        McpToolListSnapshot(
            id=1,
            server_id=101,
            read_date=date(2025, 1, 1),
            observed_at=datetime(2025, 1, 1, 10, 0, 0),
            tool_name="search",
            param_names=["query", "shared"],
        ),
        McpToolListSnapshot(
            id=2,
            server_id=101,
            read_date=date(2025, 1, 2),
            observed_at=datetime(2025, 1, 2, 10, 0, 0),
            tool_name="fetch",
            param_names=["shared", "url"],
        ),
        McpToolListSnapshot(
            id=3,
            server_id=202,
            read_date=date(2025, 1, 3),
            observed_at=datetime(2025, 1, 3, 10, 0, 0),
            tool_name="search",
            param_names=["shared", "query"],
        ),
    ]
    with SessionLocal() as seed_session:
        seed_session.add_all(seed_rows)
        seed_session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    @test_app.get("/api/tool-snapshot/param-name-coverage")
    def coverage_route(
        limit: int = DEFAULT_LIMIT,
        db: Session = Depends(get_session),
    ):
        return get_param_name_coverage(db, limit)

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get(
        "/api/tool-snapshot/param-name-coverage",
        params={"limit": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"total_param_names", "names"}
    assert payload["total_param_names"] == 3
    assert payload["names"][0]["param_name"] == "shared"
    assert payload["names"][0]["server_count"] == 2
    print("PASS")