"""Logic for reporting the registry-source distribution of MCP servers."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_SOURCE_UNKNOWN = "UNKNOWN"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _source_key(value: Optional[str], include_empty: bool) -> Optional[str]:
    if value is None:
        return _SOURCE_UNKNOWN
    if not value.strip():
        return value if include_empty else None
    return value


def _median_age_days(
    first_seen_values: Iterable[Optional[datetime]], now: datetime
) -> Optional[float]:
    ages: List[float] = []
    for value in first_seen_values:
        if value is None:
            continue
        age = (_utc_now() - _as_utc(value)).total_seconds() / 86400.0
        ages.append(max(0.0, age))

    if not ages:
        return None
    return float(median(ages))


def registry_source_mix(
    db: Session,
    limit: int = 50,
    include_empty: bool = False,
) -> Dict[str, Any]:
    """Return the registry-source distribution for the real server registry."""
    now = _utc_now()
    rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.first_seen,
        )
    ).all()

    grouped: Dict[str, List[Optional[datetime]]] = {}
    counts: Dict[str, int] = {}

    for registry_source, first_seen in rows:
        source = _source_key(registry_source, include_empty)
        if source is None:
            continue
        counts[source] = counts.get(source, 0) + 1
        grouped.setdefault(source, []).append(first_seen)

    total_servers = len(rows)
    ordered_sources = sorted(counts, key=lambda source: (-counts[source], source))
    if limit >= 0:
        ordered_sources = ordered_sources[:limit]

    sources: List[Dict[str, Any]] = []
    for source in ordered_sources:
        count = counts[source]
        sources.append(
            {
                "registry_source": source,
                "count": count,
                "share_pct": round((count / total_servers) * 100.0, 6)
                if total_servers
                else 0.0,
                "median_first_seen_age_days": _median_age_days(
                    grouped[source], now
                ),
            }
        )

    return {
        "total_servers": total_servers,
        "sources": sources,
        "generated_at": now.isoformat(),
    }


def get_registry_source_mix(
    db: Session,
    limit: int = 50,
    include_empty: bool = False,
) -> Dict[str, Any]:
    """Alias for :func:`registry_source_mix`."""
    return registry_source_mix(db, limit=limit, include_empty=include_empty)


def compute_registry_source_mix(
    db: Session,
    limit: int = 50,
    include_empty: bool = False,
) -> Dict[str, Any]:
    """Alias for :func:`registry_source_mix`."""
    return registry_source_mix(db, limit=limit, include_empty=include_empty)


def source_mix(
    db: Session,
    limit: int = 50,
    include_empty: bool = False,
) -> Dict[str, Any]:
    """Alias for :func:`registry_source_mix`."""
    return registry_source_mix(db, limit=limit, include_empty=include_empty)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    registry_source="alpha",
                    first_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    registry_source="beta",
                    first_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    registry_source="gamma",
                    first_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-4",
                    registry_source=None,
                    first_seen=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/sources/mix")
    def test_registry_sources_mix(
        limit: int = 50,
        include_empty: bool = False,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return registry_source_mix(
            db, limit=limit, include_empty=include_empty
        )

    def override_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    response = TestClient(test_app).get(
        "/api/registry/sources/mix",
        params={"include_empty": "true"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert len(payload["sources"]) == 4
    assert {source["registry_source"] for source in payload["sources"]} == {
        "alpha",
        "beta",
        "gamma",
        "UNKNOWN",
    }
    assert abs(sum(source["share_pct"] for source in payload["sources"]) - 100.0) < 0.01
    print("PASS")