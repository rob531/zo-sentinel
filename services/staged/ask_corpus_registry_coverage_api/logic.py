"""Logic for registry coverage over the real app data layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc, McpServerRegistry


FRESHNESS_THRESHOLD = timedelta(days=7)


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_stale(indexed_at: Optional[datetime], threshold: datetime) -> bool:
    if indexed_at is None:
        return False
    return _utc_datetime(indexed_at) < threshold


def compute_registry_coverage(db: Session) -> Dict[str, Any]:
    """Compute corpus coverage for each registry source.

    The corpus table is outer-joined to the registry so registry sources with
    no indexed servers are still included in the result.
    """
    now = datetime.now(timezone.utc)
    threshold = now - FRESHNESS_THRESHOLD

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            AskCorpusDoc.server_id,
            AskCorpusDoc.indexed_at,
        )
        .select_from(McpServerRegistry)
        .outerjoin(AskCorpusDoc, AskCorpusDoc.server_id == McpServerRegistry.server_id)
    ).all()

    source_stats: Dict[str, Dict[str, int]] = {}
    latest_indexed_at: Dict[str, Optional[datetime]] = {}

    for server_id, registry_source, indexed_server_id, indexed_at in rows:
        source = registry_source or "unknown"
        stats = source_stats.setdefault(
            source,
            {
                "registry_servers": 0,
                "indexed_servers": 0,
                "stale_indexed_servers": 0,
            },
        )
        stats["registry_servers"] += 1

        if indexed_server_id is None:
            continue

        server_key = str(server_id)
        previous = latest_indexed_at.get(server_key)
        if previous is None or (
            indexed_at is not None and _utc_datetime(indexed_at) > _utc_datetime(previous)
        ):
            latest_indexed_at[server_key] = indexed_at

        stats["indexed_servers"] += 1

    for server_id, indexed_at in latest_indexed_at.items():
        if not _is_stale(indexed_at, threshold):
            continue
        server_rows = db.execute(
            select(McpServerRegistry.registry_source).where(
                McpServerRegistry.server_id == server_id
            )
        ).first()
        if server_rows is None:
            continue
        source = server_rows[0] or "unknown"
        source_stats[source]["stale_indexed_servers"] += 1

    sources = []
    for source in sorted(source_stats):
        stats = source_stats[source]
        registry_servers = stats["registry_servers"]
        indexed_servers = stats["indexed_servers"]
        sources.append(
            {
                "registry_source": source,
                "registry_servers": registry_servers,
                "indexed_servers": indexed_servers,
                "coverage_ratio": (
                    indexed_servers / registry_servers if registry_servers else 0.0
                ),
                "stale_indexed_servers": stats["stale_indexed_servers"],
            }
        )

    return {
        "generated_at": now.isoformat(),
        "sources": sources,
        "totals": {
            "registry_servers": sum(item["registry_servers"] for item in sources),
            "indexed_servers": sum(item["indexed_servers"] for item in sources),
            "stale_servers": sum(item["stale_indexed_servers"] for item in sources),
        },
    }


def get_registry_coverage(db: Session) -> Dict[str, Any]:
    """Return registry coverage for the API layer."""
    return compute_registry_coverage(db)


def registry_coverage(db: Session) -> Dict[str, Any]:
    """Backward-compatible name for registry coverage computation."""
    return compute_registry_coverage(db)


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
    McpServerRegistry.__table__.create(engine)
    AskCorpusDoc.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        for server_id, source in (
            ("server-1", "source-a"),
            ("server-2", "source-a"),
            ("server-3", "source-a"),
            ("server-4", "source-b"),
            ("server-5", "source-b"),
        ):
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=server_id,
                    registry_source=source,
                )
            )

        session.add(
            AskCorpusDoc(
                server_id="server-1",
                content_hash="current-hash",
                indexed_at=datetime.now(timezone.utc),
                terms=["current"],
            )
        )
        session.add(
            AskCorpusDoc(
                server_id="server-2",
                content_hash="stale-hash",
                indexed_at=datetime.now(timezone.utc) - timedelta(days=8),
                terms=["stale"],
            )
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/ask-corpus/registry-coverage")
    def read_registry_coverage(db: Session = Depends(get_session)):
        return compute_registry_coverage(db)

    response = TestClient(test_app).get("/api/ask-corpus/registry-coverage")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["totals"]["indexed_servers"] == 2
    assert payload["totals"]["stale_servers"] == 1
    assert {item["registry_source"] for item in payload["sources"]} == {
        "source-a",
        "source-b",
    }
    print("PASS")