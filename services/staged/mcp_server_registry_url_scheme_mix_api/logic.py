"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative MCP server registry through the real application
session and classifies registry URLs without network access or writes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


SCHEME_ORDER = ("https", "http", "wss", "ws", "other", "null")


def classify_url_scheme(url: Optional[str]) -> str:
    """Return the normalized URL scheme bucket for a registry URL."""
    if url is None:
        return "null"

    text = str(url).strip()
    if not text:
        return "null"

    try:
        scheme = urlsplit(text).scheme.lower()
    except ValueError:
        return "other"

    if scheme in {"https", "http", "wss", "ws"}:
        return scheme
    return "other"


def get_url_scheme_mix(db: Session) -> Dict[str, Any]:
    """Compute scheme counts and distinct-server counts for the registry."""
    rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.url)
    ).all()

    counts: Dict[str, int] = {scheme: 0 for scheme in SCHEME_ORDER}
    distinct_servers: Dict[str, set] = {scheme: set() for scheme in SCHEME_ORDER}

    for server_id, url in rows:
        scheme = classify_url_scheme(url)
        counts[scheme] += 1
        distinct_servers[scheme].add(server_id)

    buckets: List[Dict[str, Any]] = [
        {
            "scheme": scheme,
            "count": counts[scheme],
            "distinct_servers": len(distinct_servers[scheme]),
        }
        for scheme in SCHEME_ORDER
    ]

    return {
        "total": len(rows),
        "buckets": buckets,
        "missing_url_count": counts["null"],
    }


def url_scheme_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the scheme-mix computation."""
    return get_url_scheme_mix(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    seed_rows = [
        ("self-test-https-1", "https://example.com/one"),
        ("self-test-https-2", "https://example.com/two"),
        ("self-test-http-1", "http://example.com/three"),
        ("self-test-http-2", "http://example.com/four"),
        ("self-test-wss-1", "wss://example.com/five"),
        ("self-test-null-1", None),
    ]

    with TestSession() as session:
        for server_id, url in seed_rows:
            session.add(McpServerRegistry(server_id=server_id, url=url))
        session.commit()

    def get_test_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = get_test_session

    @that_app.get("/api/registry/url-scheme-mix")
    def url_scheme_mix_endpoint(db: Session = Depends(get_session)):
        return get_url_scheme_mix(db)

    with TestClient(that_app) as client:
        response = client.get("/api/registry/url-scheme-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == len(seed_rows)
        assert payload["missing_url_count"] == 1
        buckets = {bucket["scheme"]: bucket for bucket in payload["buckets"]}
        assert buckets["https"]["count"] == 2
        assert buckets["http"]["count"] == 2
        assert buckets["wss"]["count"] == 1
        assert buckets["null"]["count"] == 1

    print("PASS")