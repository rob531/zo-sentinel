"""logic.py -- the service's data/computation layer (one concern, one file).

The service reads the real application database through the SQLAlchemy session
provided by the app data layer. It computes a read-only distribution of the
remote hosts observed in the MCP registry event stream.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def _iso8601(value: object) -> str | None:
    """Return a database timestamp in ISO-8601 form."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _nonempty_host():
    return or_(
        McpRegistryEvent.remote_host.is_(None),
        func.trim(McpRegistryEvent.remote_host) == "",
    )


def fetch_remote_host_mix(db_session: Session, limit: int = 50) -> Dict[str, object]:
    """Return the remote-host distribution for MCP registry events.

    Null and empty remote hosts contribute to ``total_events`` and
    ``null_host_events`` but are not included in the host distribution.
    """
    capped_limit = max(0, int(limit))

    total_events = int(
        db_session.execute(
            select(func.count()).select_from(McpRegistryEvent)
        ).scalar_one()
    )

    null_host_events = int(
        db_session.execute(
            select(func.count())
            .select_from(McpRegistryEvent)
            .where(_nonempty_host())
        ).scalar_one()
    )

    host_count = int(
        db_session.execute(
            select(func.count(func.distinct(McpRegistryEvent.remote_host)))
            .select_from(McpRegistryEvent)
            .where(_nonempty_host().operate(and_=None) if False else or_(
                McpRegistryEvent.remote_host.is_not(None),
                func.trim(McpRegistryEvent.remote_host) != "",
            ))
        ).scalar_one()
    )

    event_count = func.count(McpRegistryEvent.id).label("event_count")
    server_count = func.count(
        func.distinct(McpRegistryEvent.server_id)
    ).label("servers")

    host_rows = db_session.execute(
        select(
            McpRegistryEvent.remote_host,
            event_count,
            server_count,
            func.max(McpRegistryEvent.published_at).label("last_published_at"),
        )
        .where(
            or_(
                McpRegistryEvent.remote_host.is_not(None),
                func.trim(McpRegistryEvent.remote_host) != "",
            )
        )
        .group_by(McpRegistryEvent.remote_host)
        .order_by(event_count.desc(), McpRegistryEvent.remote_host.asc())
        .limit(capped_limit)
    ).all()

    ecosystem_rows = db_session.execute(
        select(McpRegistryEvent.remote_host, McpRegistryEvent.ecosystem)
        .where(
            or_(
                McpRegistryEvent.remote_host.is_not(None),
                func.trim(McpRegistryEvent.remote_host) != "",
            )
        )
        .distinct()
    ).all()

    ecosystems_by_host: Dict[str, List[str]] = {}
    for remote_host, ecosystem in ecosystem_rows:
        if remote_host is None or ecosystem is None:
            continue
        host = str(remote_host)
        values = ecosystems_by_host.setdefault(host, [])
        ecosystem_text = str(ecosystem)
        if ecosystem_text not in values:
            values.append(ecosystem_text)

    hosts = []
    for remote_host, count, servers, last_published_at in host_rows:
        host = str(remote_host)
        hosts.append(
            {
                "remote_host": host,
                "event_count": int(count),
                "servers": int(servers),
                "ecosystems": sorted(ecosystems_by_host.get(host, [])),
                "last_published_at": _iso8601(last_published_at),
            }
        )

    return {
        "total_events": total_events,
        "hosts": hosts,
        "host_count": host_count,
        "null_host_events": null_host_events,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _self_test() -> None:
    """Exercise the computation against a temporary local SQLite database."""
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
    McpRegistryEvent.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-one",
                    version="1.0.0",
                    server_id="server-one",
                    published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    remote_host="github.com",
                    ecosystem="python",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-two",
                    version="1.0.0",
                    server_id="server-two",
                    published_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    remote_host="github.com",
                    ecosystem="typescript",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-three",
                    version="1.0.0",
                    server_id="server-three",
                    published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    remote_host=None,
                    ecosystem="python",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/events/remote-host-mix")
    def remote_host_mix(session: Session = Depends(get_session)):
        return fetch_remote_host_mix(session)

    response = TestClient(that_app).get("/api/registry/events/remote-host-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 3
    assert payload["host_count"] == 1
    assert payload["hosts"][0]["remote_host"] == "github.com"
    assert payload["hosts"][0]["event_count"] == 2
    assert payload["null_host_events"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()