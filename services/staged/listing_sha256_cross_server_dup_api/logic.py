"""logic.py -- listing SHA-256 duplicate detection over the real listing history."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


ListingRow = Tuple[Any, Any, Any, Any, Any]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    raise TypeError(f"unsupported observed_at value: {type(value)!r}")


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _observation_key(value: Any) -> datetime:
    return _as_utc(value)


def compute_listing_duplicate_clusters(
    rows: Iterable[Sequence[Any]],
    *,
    days: int = 30,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Return listing SHA-256 values published by multiple distinct servers.

    Each input row is ``(server_id, listing_sha256, name, registry_source,
    observed_at)``. Multiple observations of one server are collapsed into a
    single server entry while retaining its first and last observation.
    """
    grouped: Dict[str, Dict[Any, Dict[str, Any]]] = defaultdict(dict)

    for row in rows:
        server_id, listing_sha256, name, registry_source, observed_at = row
        if listing_sha256 is None:
            continue
        digest = str(listing_sha256).strip()
        if not digest:
            continue

        servers = grouped[digest]
        key = str(server_id)
        current = servers.get(key)
        if current is None:
            current = {
                "server_id": server_id,
                "name": name,
                "registry_source": registry_source,
                "first_observed": observed_at,
                "last_observed": observed_at,
                "_first_key": _observation_key(observed_at),
                "_last_key": _observation_key(observed_at),
            }
            servers[key] = current
            continue

        observed_key = _observation_key(observed_at)
        if observed_key < current["_first_key"]:
            current["first_observed"] = observed_at
            current["_first_key"] = observed_key
        if observed_key >= current["_last_key"]:
            current["name"] = name
            current["registry_source"] = registry_source
            current["last_observed"] = observed_at
            current["_last_key"] = observed_key

    clusters: List[Dict[str, Any]] = []
    for listing_sha256, servers_by_id in grouped.items():
        if len(servers_by_id) < 2:
            continue

        servers = [
            {
                "server_id": server["server_id"],
                "name": server["name"],
                "registry_source": server["registry_source"],
                "first_observed": _iso(server["first_observed"]),
                "last_observed": _iso(server["last_observed"]),
            }
            for server in servers_by_id.values()
        ]
        servers.sort(key=lambda item: str(item["server_id"]))
        clusters.append(
            {
                "listing_sha256": listing_sha256,
                "server_count": len(servers),
                "servers": servers,
            }
        )

    clusters.sort(key=lambda cluster: (-cluster["server_count"], cluster["listing_sha256"]))
    if limit is not None:
        clusters = clusters[: max(0, int(limit))]

    return {
        "days": int(days),
        "generated_at": _now().isoformat(),
        "duplicate_cluster_count": len(clusters),
        "duplicate_server_count": sum(cluster["server_count"] for cluster in clusters),
        "clusters": clusters,
    }


def fetch_listing_duplicate_rows(db: Session, days: int = 30) -> List[ListingRow]:
    """Read listing observations from the real application database."""
    cutoff = _now() - timedelta(days=max(0, int(days)))
    result = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.listing_sha256,
            McpListingHistory.name,
            McpListingHistory.registry_source,
            McpListingHistory.observed_at,
        )
        .where(McpListingHistory.observed_at >= cutoff)
        .order_by(McpListingHistory.observed_at.asc())
    )
    return [tuple(row) for row in result.all()]


def build_listing_duplicate_report(
    db: Session,
    days: int = 30,
    limit: int = 50,
) -> Dict[str, Any]:
    """Query the real listing history and compute duplicate clusters."""
    rows = fetch_listing_duplicate_rows(db, days=days)
    return compute_listing_duplicate_clusters(rows, days=days, limit=limit)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="deadbeef",
                    name="Server A",
                    registry_source="registry-a",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="deadbeef",
                    name="Server B",
                    registry_source="registry-b",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="unique",
                    name="Server C",
                    registry_source="registry-c",
                    observed_at=now,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/listing-duplicates")
    def listing_duplicates(
        days: int = 30,
        limit: int = 50,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return build_listing_duplicate_report(db, days=days, limit=limit)

    def override_session():
        with testing_session() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/registry/listing-duplicates")
    assert response.status_code == 200
    payload = response.json()
    assert payload["duplicate_cluster_count"] == 1
    assert payload["clusters"][0]["server_count"] == 2
    assert {
        server["server_id"] for server in payload["clusters"][0]["servers"]
    } == {"server-a", "server-b"}
    print("PASS")