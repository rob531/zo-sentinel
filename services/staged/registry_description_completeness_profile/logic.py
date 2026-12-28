"""logic.py -- description completeness and size metrics for the registry."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


LENGTH_BUCKETS = ("1-80", "81-300", "301-1000", ">1000")


def _length_bucket(length: int) -> str:
    if length <= 80:
        return "1-80"
    if length <= 300:
        return "81-300"
    if length <= 1000:
        return "301-1000"
    return ">1000"


def description_completeness_profile(db: Session) -> Dict[str, Any]:
    """Measure description completeness and length across the server registry."""
    rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.description,
            McpServerRegistry.url,
            McpServerRegistry.name,
        )
    ).all()

    total_servers = len(rows)
    description_missing = 0
    url_missing = 0
    name_missing = 0
    bucket_counts = {bucket: 0 for bucket in LENGTH_BUCKETS}
    source_stats: Dict[str, Dict[str, int]] = {}

    for registry_source, description, url, name in rows:
        source = registry_source or "unknown"
        if source not in source_stats:
            source_stats[source] = {
                "servers": 0,
                "description_missing": 0,
            }

        source_stats[source]["servers"] += 1

        if description is None or not description.strip():
            description_missing += 1
            source_stats[source]["description_missing"] += 1
        else:
            bucket = _length_bucket(len(description))
            bucket_counts[bucket] += 1

        if url is None or not url.strip():
            url_missing += 1
        if name is None or not name.strip():
            name_missing += 1

    by_source: List[Dict[str, Any]] = []
    for source in sorted(source_stats):
        stats = source_stats[source]
        by_source.append(
            {
                "registry_source": source,
                "servers": stats["servers"],
                "description_missing": stats["description_missing"],
                "missing_rate": (
                    stats["description_missing"] / stats["servers"]
                    if stats["servers"]
                    else 0.0
                ),
            }
        )

    return {
        "total_servers": total_servers,
        "description_missing": description_missing,
        "description_missing_rate": (
            description_missing / total_servers if total_servers else 0.0
        ),
        "url_missing": url_missing,
        "name_missing": name_missing,
        "by_length_bucket": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in LENGTH_BUCKETS
        ],
        "by_source": by_source,
    }


compute_description_completeness_profile = description_completeness_profile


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
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="registry-1",
                    name="Missing description",
                    registry_source="alpha",
                    url="https://example.test/1",
                    description=None,
                ),
                McpServerRegistry(
                    server_id="registry-2",
                    name="Short description",
                    registry_source="alpha",
                    url="https://example.test/2",
                    description="0123456789",
                ),
                McpServerRegistry(
                    server_id="registry-3",
                    name="Medium description",
                    registry_source="beta",
                    url="https://example.test/3",
                    description="x" * 500,
                ),
                McpServerRegistry(
                    server_id="registry-4",
                    name="Long description",
                    registry_source="beta",
                    url=None,
                    description="x" * 1001,
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/description-completeness")
    def description_completeness(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return description_completeness_profile(db)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/registry/description-completeness"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["description_missing"] == 1
    assert payload["url_missing"] == 1
    assert len(payload["by_length_bucket"]) >= 3
    print("PASS")


if __name__ == "__main__":
    _self_test()