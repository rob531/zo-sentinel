"""Data and computation layer for the tool snapshot name-prefix API."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Iterable

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def tool_name_prefix_counts(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return prefix observation counts and the total number of observations."""
    rows = db.execute(
        select(
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
        )
    ).all()

    observations: Dict[str, int] = defaultdict(int)
    servers: Dict[str, set[Any]] = defaultdict(set)

    for tool_name, server_id in rows:
        prefix = (tool_name or "").split("_", 1)[0]
        observations[prefix] += 1
        servers[prefix].add(server_id)

    ordered = sorted(
        (
            {
                "prefix": prefix,
                "observations": count,
                "servers": len(servers[prefix]),
            }
            for prefix, count in observations.items()
        ),
        key=lambda item: (-item["observations"], item["prefix"]),
    )

    if limit is not None:
        ordered = ordered[: max(0, limit)]

    return {
        "prefixes": ordered,
        "total_observations": len(rows),
    }


def get_tool_name_prefix_counts(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the get_* naming convention."""
    return tool_name_prefix_counts(db, limit)


def get_prefix_counts(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the prefix_counts naming convention."""
    return tool_name_prefix_counts(db, limit)


router = APIRouter(prefix="/api")


@router.get("/tool-snapshots/tool-name-prefix")
def tool_name_prefix_api(
    limit: int = Query(default=25, ge=0),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Group tool snapshot names by their leading underscore-delimited segment."""
    return tool_name_prefix_counts(db, limit)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    read_date=datetime.now(timezone.utc),
                    server_id=1,
                    tool_name="read_file",
                ),
                McpToolListSnapshot(
                    id=2,
                    read_date=datetime.now(timezone.utc),
                    server_id=1,
                    tool_name="write_file",
                ),
                McpToolListSnapshot(
                    id=3,
                    read_date=datetime.now(timezone.utc),
                    server_id=2,
                    tool_name="list_dir",
                ),
                McpToolListSnapshot(
                    id=4,
                    read_date=datetime.now(timezone.utc),
                    server_id=2,
                    tool_name="fetch",
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/tool-snapshots/tool-name-prefix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_observations"] == 4
        counts = {item["prefix"]: item["observations"] for item in payload["prefixes"]}
        assert counts["read"] == 1
        assert counts["write"] == 1

    print("PASS")