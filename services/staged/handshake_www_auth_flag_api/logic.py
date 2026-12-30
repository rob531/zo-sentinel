"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real McpHandshakeReading model through the app SQLAlchemy session and
summarizes www-auth exposure by protocol version.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def get_www_auth_flag_breakdown(db: Session) -> Dict[str, Any]:
    """Return www-auth presence counts grouped by protocol version.

    The status counters describe the readings in each protocol-version group.
    A blank www-auth value is treated as absent; any non-blank value is present.
    """
    rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            McpHandshakeReading.www_auth,
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    total_readings = 0
    www_auth_present = 0
    www_auth_absent = 0

    for protocol_version, www_auth, init_status, tools_status in rows:
        protocol = protocol_version or "unknown"
        if protocol not in grouped:
            grouped[protocol] = {
                "protocol_version": protocol,
                "present": 0,
                "absent": 0,
                "total": 0,
                "init_status_counts": Counter(),
                "tools_status_counts": Counter(),
            }

        group = grouped[protocol]
        is_present = www_auth is not None and str(www_auth).strip() != ""
        group["total"] += 1
        group["present" if is_present else "absent"] += 1
        group["init_status_counts"][init_status or "unknown"] += 1
        group["tools_status_counts"][tools_status or "unknown"] += 1

        total_readings += 1
        if is_present:
            www_auth_present += 1
        else:
            www_auth_absent += 1

    by_protocol_version: List[Dict[str, Any]] = []
    for protocol in sorted(grouped):
        group = grouped[protocol]
        by_protocol_version.append(
            {
                "protocol_version": group["protocol_version"],
                "present": group["present"],
                "absent": group["absent"],
                "total": group["total"],
                "init_status_counts": dict(group["init_status_counts"]),
                "tools_status_counts": dict(group["tools_status_counts"]),
            }
        )

    return {
        "total_readings": total_readings,
        "www_auth_present": www_auth_present,
        "www_auth_absent": www_auth_absent,
        "by_protocol_version": by_protocol_version,
    }


def summarize_www_auth_flags(db: Session) -> Dict[str, Any]:
    """Compatibility name for the www-auth flag summary."""
    return get_www_auth_flag_breakdown(db)


def get_www_auth_flag_summary(db: Session) -> Dict[str, Any]:
    """Compatibility name for the www-auth flag summary."""
    return get_www_auth_flag_breakdown(db)


def www_auth_flag_breakdown(db: Session) -> Dict[str, Any]:
    """Compatibility name for the www-auth flag summary."""
    return get_www_auth_flag_breakdown(db)


if __name__ == "__main__":
    from datetime import date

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
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with testing_session() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-one",
                    read_date=date(2024, 1, 1),
                    init_status="ok",
                    tools_status="ok",
                    protocol_version="2024-11-05",
                    www_auth="Basic realm=\"mcp\"",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-two",
                    read_date=date(2024, 1, 2),
                    init_status="ok",
                    tools_status="failed",
                    protocol_version="2024-11-05",
                    www_auth=None,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-three",
                    read_date=date(2024, 1, 3),
                    init_status="failed",
                    tools_status="ok",
                    protocol_version="2025-03-26",
                    www_auth="Bearer",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/www-auth-flag")
    def www_auth_flag_endpoint(db: Session = Depends(get_session)):
        return get_www_auth_flag_breakdown(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/www-auth-flag")
        assert response.status_code == 200
        payload = response.json()
        assert payload["www_auth_present"] == 2
        assert payload["www_auth_absent"] == 1
        assert payload["total_readings"] == 3
        assert len(payload["by_protocol_version"]) == 2

    print("PASS")