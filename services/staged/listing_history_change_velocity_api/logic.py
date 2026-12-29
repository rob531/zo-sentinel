"""Data and computation layer for listing history change velocity."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _field_names(value: Any) -> List[str]:
    """Return field names from the supported changed_fields representations."""
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        items: Iterable[Any] = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = text
        if isinstance(decoded, (list, tuple, set)):
            items = decoded
        elif isinstance(decoded, dict):
            items = decoded.keys()
        else:
            items = [text]
    elif isinstance(value, dict):
        items = value.keys()
    else:
        items = [value]

    names: List[str] = []
    for item in items:
        if isinstance(item, dict):
            names.extend(str(key).strip() for key in item if str(key).strip())
            continue
        text = str(item).strip()
        if not text:
            continue
        names.extend(part.strip() for part in text.split(",") if part.strip())
    return names


def _is_changed(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) > 0
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return False
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            return True
        if isinstance(decoded, (list, tuple, set, dict)):
            return len(decoded) > 0
        return True
    return True


def _compute(db: Session, days: int, lane: Optional[str]) -> Dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))
    query = select(
        McpListingHistory.server_id,
        McpListingHistory.listing_sha256,
        McpListingHistory.changed_fields,
        McpListingHistory.observed_at,
    ).where(McpListingHistory.observed_at >= cutoff)

    if lane:
        query = query.where(McpListingHistory.lane == lane)

    rows = db.execute(query).all()

    servers: set[str] = set()
    sha_by_server: Dict[str, set[str]] = {}
    changes_by_server: Dict[str, int] = {}
    last_observed_by_server: Dict[str, datetime] = {}
    changed_field_counts: Dict[str, int] = {}
    changed_observations = 0

    for server_id, listing_sha256, changed_fields, observed_at in rows:
        server_key = "" if server_id is None else str(server_id)
        if server_id is not None:
            servers.add(server_key)
        sha_by_server.setdefault(server_key, set())
        if listing_sha256 is not None and str(listing_sha256):
            sha_by_server[server_key].add(str(listing_sha256))

        if observed_at is not None:
            previous = last_observed_by_server.get(server_key)
            if previous is None or observed_at > previous:
                last_observed_by_server[server_key] = observed_at

        if _is_changed(changed_fields):
            changed_observations += 1
            changes_by_server[server_key] = changes_by_server.get(server_key, 0) + 1
            for name in _field_names(changed_fields):
                changed_field_counts[name] = changed_field_counts.get(name, 0) + 1

    top_churned = [
        {
            "server_id": server_id,
            "changes": changes_by_server[server_id],
            "last_observed_at": last_observed_by_server[server_id].isoformat(),
        }
        for server_id in changes_by_server
        if server_id and changes_by_server[server_id] > 0
    ]
    top_churned.sort(
        key=lambda item: (item["changes"], item["last_observed_at"]),
        reverse=True,
    )

    distinct_sha = sum(len(values) for values in sha_by_server.values())
    observations = len(rows)
    change_rate = changed_observations / observations if observations else 0.0

    return {
        "days": int(days),
        "lane": lane or "all",
        "observations": observations,
        "servers": len(servers),
        "changed_observations": changed_observations,
        "change_rate": float(change_rate),
        "distinct_sha": distinct_sha,
        "top_churned": top_churned[:10],
        "changed_field_counts": changed_field_counts,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def compute_change_velocity(
    days: int,
    lane: Optional[str] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Compute listing churn over the requested number of days and lane."""
    if db is not None:
        return _compute(db, days, lane)

    session = get_session()
    owns_session = hasattr(session, "__next__")
    if owns_session:
        session = next(session)
    try:
        return _compute(session, days, lane)
    finally:
        if owns_session:
            close = getattr(session, "close", None)
            if close is not None:
                close()


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_db = TestSession()
    now = datetime.now(timezone.utc)

    test_db.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-a",
                listing_sha256="sha-a-1",
                changed_fields='["description"]',
                lane="alpha",
                observed_at=now,
            ),
            McpListingHistory(
                id=2,
                server_id="server-a",
                listing_sha256="sha-a-2",
                changed_fields='["name"]',
                lane="alpha",
                observed_at=now,
            ),
            McpListingHistory(
                id=3,
                server_id="server-b",
                listing_sha256="sha-b-1",
                changed_fields='["description"]',
                lane="beta",
                observed_at=now,
            ),
            McpListingHistory(
                id=4,
                server_id="server-b",
                listing_sha256="sha-b-2",
                changed_fields="",
                lane="beta",
                observed_at=now,
            ),
        ]
    )
    test_db.commit()

    local_app = FastAPI()

    def override_get_session():
        yield test_db

    local_app.dependency_overrides[get_session] = override_get_session

    result = compute_change_velocity(days=30, lane=None, db=test_db)
    assert result["observations"] == 4
    assert result["changed_observations"] == 3
    assert 0 <= result["change_rate"] <= 1
    assert result["top_churned"][0]["server_id"] in {"server-a", "server-b"}
    assert result["top_churned"][0]["changes"] >= 1
    assert all(isinstance(value, int) for value in result["changed_field_counts"].values())
    print("PASS")