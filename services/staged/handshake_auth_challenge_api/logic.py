"""Logic for reporting MCP handshake authentication challenges."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _challenge_condition() -> Any:
    return McpHandshakeReading.www_auth.is_not(None) & (
        McpHandshakeReading.www_auth != ""
    )


def get_handshake_auth_challenge_summary(db: Session) -> Dict[str, Any]:
    """Return per-server challenge counts and the observed challenge schemes."""
    challenge_count = func.count(case((_challenge_condition(), 1), else_=None))

    server_rows = db.execute(
        select(
            McpHandshakeReading.server_name,
            func.count(),
            challenge_count,
        )
        .group_by(McpHandshakeReading.server_name)
    ).all()

    servers = []
    for server_name, readings, challenged in server_rows:
        readings = int(readings or 0)
        challenged = int(challenged or 0)
        servers.append(
            {
                "server_name": server_name or "unknown",
                "readings": readings,
                "challenged": challenged,
                "challenge_rate": challenged / readings if readings else 0.0,
            }
        )
    servers.sort(key=lambda item: item["server_name"])

    challenge_values = db.execute(
        select(McpHandshakeReading.www_auth).where(_challenge_condition())
    ).scalars().all()

    scheme_counts: Counter[str] = Counter()
    for value in challenge_values:
        if value is None:
            continue
        value = value.strip()
        if not value:
            continue
        scheme = value.split(None, 1)[0]
        if scheme:
            scheme_counts[scheme] += 1

    schemes = [
        {"scheme": scheme, "count": count}
        for scheme, count in sorted(scheme_counts.items())
    ]
    return {"servers": servers, "schemes": schemes}


# Compatibility aliases for callers using the service-specific naming variants.
def handshake_auth_challenge_summary(db: Session) -> Dict[str, Any]:
    return get_handshake_auth_challenge_summary(db)


def get_handshake_auth_challenge_data(db: Session) -> Dict[str, Any]:
    return get_handshake_auth_challenge_summary(db)


def get_auth_challenge_summary(db: Session) -> Dict[str, Any]:
    return get_handshake_auth_challenge_summary(db)


def _self_test() -> None:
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
    TestingSessionLocal = sessionmaker(bind=engine)
    McpHandshakeReading.__table__.create(bind=engine)

    db = TestingSessionLocal()
    db.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id=1,
                server_name="alpha",
                read_date=datetime.now(timezone.utc),
                www_auth="Bearer token-alpha",
            ),
            McpHandshakeReading(
                id=2,
                server_id=1,
                server_name="alpha",
                read_date=datetime.now(timezone.utc),
                www_auth="Basic alpha",
            ),
            McpHandshakeReading(
                id=3,
                server_id=2,
                server_name="beta",
                read_date=datetime.now(timezone.utc),
                www_auth=None,
            ),
            McpHandshakeReading(
                id=4,
                server_id=2,
                server_name="beta",
                read_date=datetime.now(timezone.utc),
                www_auth="",
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/handshake/auth-challenge")
    def auth_challenge(session: Session = Depends(get_session)):
        return get_handshake_auth_challenge_summary(session)

    with TestClient(local_app) as client:
        response = client.get("/api/handshake/auth-challenge")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["servers"]) == 2, payload
        assert any(
            server["server_name"] == "alpha"
            and server["challenged"] == 2
            for server in payload["servers"]
        ), payload

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()