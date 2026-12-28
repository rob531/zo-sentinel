from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Iterable, List, Set

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _capability_keys(value: Any) -> Iterable[str]:
    """Return the top-level keys from a capabilities JSON value."""
    if value is None:
        return ()

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return ()

    if isinstance(value, dict):
        return tuple(str(key) for key in value.keys())

    return ()


def capability_matrix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Build a capability matrix from the real handshake readings table."""
    rows = db.execute(
        select(
            McpHandshakeReading.capabilities,
            McpHandshakeReading.server_id,
            McpHandshakeReading.protocol_version,
        )
    ).all()

    servers: Dict[str, Set[str]] = {}
    protocols: Dict[str, Dict[str, int]] = {}

    for capabilities, server_id, protocol_version in rows:
        for capability in _capability_keys(capabilities):
            servers.setdefault(capability, set())
            protocols.setdefault(capability, {})

            if server_id is not None:
                servers[capability].add(str(server_id))

            if protocol_version is not None:
                version = str(protocol_version)
                protocols[capability][version] = protocols[capability].get(version, 0) + 1

    capability_rows = []
    for capability in sorted(servers):
        protocol_rows = [
            {"protocol_version": version, "count": count}
            for version, count in sorted(protocols[capability].items())
        ]
        capability_rows.append(
            {
                "capability": capability,
                "server_count": len(servers[capability]),
                "protocol_versions": protocol_rows,
            }
        )

    return {
        "total_readings": len(rows),
        "capability_count": len(capability_rows),
        "capabilities": capability_rows,
    }


def build_capability_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the build_* convention."""
    return capability_matrix(db)


def get_capability_matrix(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers that use the get_* convention."""
    return capability_matrix(db)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    testing_session.add_all(
        [
            McpHandshakeReading(
                server_id="server-a",
                read_date=datetime.utcnow(),
                protocol_version="1.0",
                capabilities={"search": {}, "fetch": {}},
            ),
            McpHandshakeReading(
                server_id="server-b",
                read_date=datetime.utcnow(),
                protocol_version="2.0",
                capabilities={"search": {}},
            ),
            McpHandshakeReading(
                server_id="server-c",
                read_date=datetime.utcnow(),
                protocol_version="1.0",
                capabilities={"fetch": {}},
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/handshake/capability-matrix")
    def matrix_endpoint(db: Session = Depends(get_session)):
        return capability_matrix(db)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/capability-matrix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["capability_count"] >= 2
    search = next(
        item for item in payload["capabilities"] if item["capability"] == "search"
    )
    assert search["server_count"] == 2

    testing_session.close()
    engine.dispose()
    print("PASS")