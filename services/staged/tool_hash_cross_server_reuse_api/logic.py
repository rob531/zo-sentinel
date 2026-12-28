"""logic.py -- cross-server tool hash reuse analysis over the real app data layer."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import desc, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def cross_server_hash_reuse(db: Session) -> Dict[str, Any]:
    """Find tool hashes observed on more than one distinct server."""
    server_count = func.count(distinct(McpToolListSnapshot.server_id))
    occurrences = func.count()

    grouped = db.execute(
        select(
            McpToolListSnapshot.tool_sha256,
            server_count.label("server_count"),
            occurrences.label("occurrences"),
        )
        .where(McpToolListSnapshot.tool_sha256.is_not(None))
        .group_by(McpToolListSnapshot.tool_sha256)
        .having(server_count > 1)
        .order_by(
            desc("server_count"),
            desc("occurrences"),
            McpToolListSnapshot.tool_sha256,
        )
    ).all()

    hashes = [row.tool_sha256 for row in grouped]
    names_by_hash: Dict[str, List[str]] = {tool_hash: [] for tool_hash in hashes}
    if hashes:
        name_rows = db.execute(
            select(
                McpToolListSnapshot.tool_sha256,
                McpToolListSnapshot.tool_name,
            )
            .where(McpToolListSnapshot.tool_sha256.in_(hashes))
            .distinct()
            .order_by(
                McpToolListSnapshot.tool_sha256,
                McpToolListSnapshot.tool_name,
            )
        ).all()
        for tool_hash, tool_name in name_rows:
            if tool_name not in names_by_hash[tool_hash]:
                names_by_hash[tool_hash].append(tool_name)

    reused = [
        {
            "tool_sha256": row.tool_sha256,
            "server_count": int(row.server_count),
            "tool_names": names_by_hash[row.tool_sha256],
            "occurrences": int(row.occurrences),
        }
        for row in grouped
    ]
    return {"reused": reused, "total_reused": len(reused)}


def get_cross_server_hash_reuse(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service query."""
    return cross_server_hash_reuse(db)


def tool_hash_cross_server_reuse(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service query."""
    return cross_server_hash_reuse(db)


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
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    read_date=datetime(2025, 1, 1),
                    server_id="server_a",
                    tool_name="search",
                    tool_sha256="t1",
                ),
                McpToolListSnapshot(
                    id=2,
                    read_date=datetime(2025, 1, 2),
                    server_id="server_a",
                    tool_name="search",
                    tool_sha256="t1",
                ),
                McpToolListSnapshot(
                    id=3,
                    read_date=datetime(2025, 1, 3),
                    server_id="server_b",
                    tool_name="search",
                    tool_sha256="t1",
                ),
                McpToolListSnapshot(
                    id=4,
                    read_date=datetime(2025, 1, 4),
                    server_id="server_c",
                    tool_name="lookup",
                    tool_sha256="t2",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/cross-server-hash-reuse")
    def cross_server_hash_reuse_route(db: Session = Depends(get_session)):
        return cross_server_hash_reuse(db)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/tools/cross-server-hash-reuse")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["reused"]) == 1
        assert payload["reused"][0]["tool_sha256"] == "t1"
        assert payload["reused"][0]["server_count"] == 2
        assert payload["total_reused"] == 1

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()