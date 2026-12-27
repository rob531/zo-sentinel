"""logic.py -- read-only URL scheme analysis for recorded unauthenticated access."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401 - required real application data layer
from app.models import McpUnauthAccess


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
_MAX_SERVER_IDS = 200


def _server_id_list(server_ids: List[str]) -> Dict[str, Any]:
    """Return a bounded list while preserving the true row count separately."""
    return {
        "server_ids": server_ids[:_MAX_SERVER_IDS],
        "count": len(server_ids),
    }


def _classify_url(url: str | None) -> tuple[str, str]:
    """Return (scheme, host shape), using Python URL parsing only."""
    value = url or ""
    try:
        parsed = urlsplit(value)
        scheme = (parsed.scheme or "unknown").lower()
        hostname = (parsed.hostname or "").lower()
    except ValueError:
        return "unknown", "public"

    return scheme, "local" if hostname in _LOCAL_HOSTS else "public"


def build_report(db: Session) -> Dict[str, Any]:
    """Build the stored-data URL scheme and endpoint-shape report."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.source,
        )
    ).all()

    scheme_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    insecure_server_ids: List[str] = []
    local_server_ids: List[str] = []

    for server_id, url, source in rows:
        scheme, host_shape = _classify_url(url)
        scheme_counts[scheme] += 1
        source_counts[source or "unknown"] += 1

        if scheme != "https":
            insecure_server_ids.append(str(server_id))
        if host_shape == "local":
            local_server_ids.append(str(server_id))

    return {
        "total_rows": len(rows),
        "by_scheme": [
            {"scheme": scheme, "count": count}
            for scheme, count in sorted(scheme_counts.items())
        ],
        "by_source": [
            {"source": source, "count": count}
            for source, count in sorted(source_counts.items())
        ],
        "insecure_scheme_rows": _server_id_list(insecure_server_ids),
        "local_endpoint_rows": _server_id_list(local_server_ids),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_url_scheme_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service router."""
    return build_report(db)


def url_scheme_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service router."""
    return build_report(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    McpUnauthAccess.__table__.create(engine)

    seeded = SessionLocal()
    seeded.add_all(
        [
            McpUnauthAccess(
                server_id="http-public",
                url="http://example.test/agent",
                source="seed",
                unauth_access=True,
            ),
            McpUnauthAccess(
                server_id="https-public",
                url="https://example.test/agent",
                source="seed",
                unauth_access=True,
            ),
            McpUnauthAccess(
                server_id="ws-public",
                url="ws://example.test/agent",
                source="seed",
                unauth_access=True,
            ),
            McpUnauthAccess(
                server_id="http-local",
                url="http://localhost:8765/agent",
                source="seed",
                unauth_access=True,
            ),
            McpUnauthAccess(
                server_id="ws-local",
                url="ws://127.0.0.1:8765/agent",
                source="seed",
                unauth_access=True,
            ),
        ]
    )
    seeded.commit()
    seeded.close()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/url-scheme-mix")
    def report(session: Session = __import__("fastapi").Depends(get_session)):
        return build_report(session)

    def override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_session
    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/url-scheme-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 5
        assert payload["insecure_scheme_rows"]["count"] == 4
        assert payload["local_endpoint_rows"]["count"] == 2
        assert "http-local" in payload["local_endpoint_rows"]["server_ids"]
        assert {item["scheme"] for item in payload["by_scheme"]} >= {"http", "https", "ws"}

    print("PASS")