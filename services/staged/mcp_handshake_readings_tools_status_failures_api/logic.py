"""logic.py -- read-only handshake failure computation over the real app models."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


def failure_counts(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return handshake failure counts for readings in the requested period."""
    cutoff = date.today() - timedelta(days=max(0, int(days)))
    rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            McpHandshakeReading.source,
        ).where(McpHandshakeReading.read_date >= cutoff)
    ).all()

    init_failures = 0
    tools_failures = 0
    either_servers = set()
    both_servers = set()
    affected_servers = set()
    source_counts: Dict[str, int] = {}

    for server_id, init_status, tools_status, source in rows:
        init_failed = init_status is not None and init_status != 0
        tools_failed = tools_status is not None and tools_status != 0

        if init_failed:
            init_failures += 1
        if tools_failed:
            tools_failures += 1

        if init_failed or tools_failed:
            either_servers.add(server_id)
            affected_servers.add(server_id)
            source_name = source or "unknown"
            source_counts[source_name] = source_counts.get(source_name, 0) + 1

        if init_failed and tools_failed:
            both_servers.add(server_id)

    by_source: List[Dict[str, Any]] = [
        {"source": source_name, "count": count}
        for source_name, count in sorted(source_counts.items())
    ]

    return {
        "init_failures": int(init_failures),
        "tools_failures": int(tools_failures),
        "either_failures": int(len(either_servers)),
        "both_failures": int(len(both_servers)),
        "affected_servers": int(len(affected_servers)),
        "by_source": by_source,
    }


def handshake_failure_counts(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility name for the handshake failure computation."""
    return failure_counts(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    class FailureResponse(BaseModel):
        days: int
        init_failures: int
        tools_failures: int
        either_failures: int
        both_failures: int
        affected_servers: int
        by_source: list[dict[str, Any]]

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = Session(engine)

    def override_get_session():
        with session_factory as session:
            yield session

    today = date.today()
    with session_factory as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="acceptance-ok",
                    read_date=today,
                    init_status=0,
                    tools_status=0,
                    source="acceptance",
                ),
                McpHandshakeReading(
                    server_id="acceptance-init",
                    read_date=today,
                    init_status=1,
                    tools_status=0,
                    source="acceptance",
                ),
                McpHandshakeReading(
                    server_id="acceptance-tools",
                    read_date=today,
                    init_status=0,
                    tools_status=1,
                    source="acceptance",
                ),
                McpHandshakeReading(
                    server_id="acceptance-both",
                    read_date=today,
                    init_status=1,
                    tools_status=1,
                    source="acceptance",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/failures", response_model=FailureResponse)
    def handshake_failures(
        days: int = Query(30),
        db: Session = Depends(get_session),
    ):
        return {"days": days, **failure_counts(db, days)}

    response = TestClient(that_app).get("/api/handshake/failures")
    assert response.status_code == 200
    payload = response.json()
    assert payload["init_failures"] == 2
    assert payload["tools_failures"] == 2
    assert payload["both_failures"] == 1
    print("PASS")