"""Logic for the WWW-Authenticate handshake profile service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _split_challenges(value: str) -> List[str]:
    """Split a WWW-Authenticate value on commas outside quoted strings."""
    challenges: List[str] = []
    current: List[str] = []
    quoted = False
    escaped = False

    for char in value:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and quoted:
            current.append(char)
            escaped = True
            continue
        if char == '"':
            quoted = not quoted
            current.append(char)
            continue
        if char == "," and not quoted:
            challenges.append("".join(current).strip())
            current = []
            continue
        current.append(char)

    challenges.append("".join(current).strip())
    return [challenge for challenge in challenges if challenge]


def _schemes_for_header(value: str) -> Set[str]:
    schemes: Set[str] = set()
    for challenge in _split_challenges(value):
        token = challenge.split(None, 1)[0].strip()
        if token:
            schemes.add(token.upper())
    return schemes


def get_www_auth_scheme_profile(db: Session) -> Dict[str, object]:
    """Build the WWW-Authenticate profile from the real handshake readings."""
    rows = db.execute(
        select(McpHandshakeReading.www_auth, McpHandshakeReading.server_id)
    ).all()

    total = len(rows)
    with_www_auth = 0
    scheme_counts: Dict[str, int] = {}
    bearer_only = 0
    multi_scheme = 0
    servers: Set[object] = set()

    for www_auth, server_id in rows:
        if www_auth is None or not str(www_auth).strip():
            continue

        with_www_auth += 1
        if server_id is not None:
            servers.add(server_id)

        schemes = _schemes_for_header(str(www_auth))
        for scheme in schemes:
            scheme_counts[scheme] = scheme_counts.get(scheme, 0) + 1
        if schemes == {"BEARER"}:
            bearer_only += 1
        if len(schemes) > 1:
            multi_scheme += 1

    return {
        "total": total,
        "with_www_auth": with_www_auth,
        "schemes": [
            {"scheme": scheme, "count": scheme_counts[scheme]}
            for scheme in sorted(scheme_counts)
        ],
        "bearer_only": bearer_only,
        "multi_scheme_readings": multi_scheme,
        "servers_with_www_auth": len(servers),
    }


# Compatibility names for routers using either common naming convention.
www_auth_scheme_profile = get_www_auth_scheme_profile
build_www_auth_scheme_profile = get_www_auth_scheme_profile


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
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-a",
                    read_date=datetime.now(timezone.utc),
                    www_auth="Bearer realm=x",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-b",
                    read_date=datetime.now(timezone.utc),
                    www_auth="Basic realm=y",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-c",
                    read_date=datetime.now(timezone.utc),
                    www_auth="",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/www-auth-scheme-profile")
    def profile(db: Session = Depends(get_session)):
        result = get_www_auth_scheme_profile(db)
        result["generated_at"] = datetime.now(timezone.utc).isoformat()
        return result

    response = TestClient(test_app).get("/api/handshake/www-auth-scheme-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["with_www_auth"] == 2
    assert {"scheme": "BEARER", "count": 1} in payload["schemes"]
    print("PASS")