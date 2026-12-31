"""logic.py -- the service's data/computation layer (one concern, one file).

Reads real MCP tool-list snapshots through the application ORM and computes
parameter-count buckets without re-running the model scorer.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.models import McpToolListSnapshot


BUCKET_NAMES = ("0", "1", "2-4", "5-9", "10+")
BUCKET_LABELS = {
    "0": "0",
    "1": "1",
    "2-4": "2-4",
    "5-9": "5-9",
    "10+": "10+",
}


def _parameter_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return 0
        if isinstance(decoded, (list, tuple)):
            return len(decoded)
    return 0


def _bucket_for(count: int) -> str:
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count <= 4:
        return "2-4"
    if count <= 9:
        return "5-9"
    return "10+"


def get_param_count_buckets(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return tool and server counts grouped by parameter-count bucket."""
    statement = select(
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.param_names,
        McpToolListSnapshot.source,
    )
    if source is not None:
        statement = statement.where(McpToolListSnapshot.source == source)

    rows = db.execute(statement).all()

    tool_counts = {bucket: 0 for bucket in BUCKET_NAMES}
    server_ids_by_bucket = {bucket: set() for bucket in BUCKET_NAMES}
    all_server_ids = set()
    source_tools: Dict[str, int] = {}

    for server_id, param_names, row_source in rows:
        bucket = _bucket_for(_parameter_count(param_names))
        tool_counts[bucket] += 1
        server_ids_by_bucket[bucket].add(server_id)
        all_server_ids.add(server_id)

        source_name = row_source if row_source is not None else "unknown"
        source_tools[source_name] = source_tools.get(source_name, 0) + 1

    buckets = [
        {
            "bucket": bucket,
            "tools": tool_counts[bucket],
            "servers": len(server_ids_by_bucket[bucket]),
        }
        for bucket in BUCKET_NAMES
    ]

    return {
        "buckets": buckets,
        "total_tools": sum(tool_counts.values()),
        "total_servers": len(all_server_ids),
        "by_source": [
            {"source": source_name, "total_tools": source_tools[source_name]}
            for source_name in sorted(source_tools)
        ],
    }


def param_count_buckets(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility alias for the service's public computation function."""
    return get_param_count_buckets(db, source=source)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    that_app = FastAPI()

    @that_app.get("/api/tools/param-count-buckets")
    def param_count_buckets_endpoint(
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_param_count_buckets(db, source=source)

    def override_get_session() -> Iterable[Session]:
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=101,
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-zero",
                    param_names=[],
                    source="registry",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=102,
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-one",
                    param_names=["arg"],
                    source="registry",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=103,
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-three",
                    param_names=["a", "b", "c"],
                    source="registry",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=104,
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-twelve",
                    param_names=list(range(12)),
                    source="registry",
                ),
            ]
        )
        session.commit()

    response = TestClient(that_app).get("/api/tools/param-count-buckets")
    assert response.status_code == 200
    payload = response.json()
    buckets = {item["bucket"]: item for item in payload["buckets"]}
    assert buckets["0"]["tools"] == 1
    assert buckets["10+"]["tools"] == 1
    assert payload["total_tools"] == 4
    print("PASS")