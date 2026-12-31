"""logic.py -- unauthenticated access URL scheme aggregation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Set, Tuple
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


SCHEME_ORDER = ("http", "https", "ws", "wss", "file", "other")
SUPPORTED_SCHEMES = frozenset(SCHEME_ORDER[:-1])


def _url_scheme(url: str | None) -> str:
    if not url:
        return "other"
    scheme = urlsplit(url).scheme.lower()
    return scheme if scheme in SUPPORTED_SCHEMES else "other"


def _url_host(url: str | None) -> str:
    if not url:
        return ""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def build_unauth_access_url_scheme_report(db: Session) -> Dict[str, Any]:
    """Aggregate real mcp_unauth_access rows by parsed URL scheme and host."""
    url_rows = db.execute(
        select(McpUnauthAccess.url, func.count())
        .group_by(McpUnauthAccess.url)
    ).all()

    distinct_rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.source,
        ).distinct()
    ).all()

    scheme_rows: Dict[str, int] = {scheme: 0 for scheme in SCHEME_ORDER}
    scheme_servers: Dict[str, Set[str]] = {scheme: set() for scheme in SCHEME_ORDER}
    scheme_sources: Dict[str, Set[str]] = {scheme: set() for scheme in SCHEME_ORDER}
    host_counts: Dict[str, int] = {}

    for url, count in url_rows:
        scheme = _url_scheme(url)
        scheme_rows[scheme] += int(count)

        host = _url_host(url)
        if host:
            host_counts[host] = host_counts.get(host, 0) + int(count)

    for server_id, url, source in distinct_rows:
        scheme = _url_scheme(url)
        scheme_servers[scheme].add(str(server_id))
        if source is not None:
            scheme_sources[scheme].add(str(source))

    schemes: List[Dict[str, Any]] = [
        {
            "scheme": scheme,
            "rows": scheme_rows[scheme],
            "distinct_servers": len(scheme_servers[scheme]),
            "distinct_sources": len(scheme_sources[scheme]),
        }
        for scheme in SCHEME_ORDER
    ]

    top_hosts = [
        {"host": host, "count": count}
        for host, count in sorted(
            host_counts.items(), key=lambda item: (-item[1], item[0])
        )[:10]
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_rows": sum(scheme_rows.values()),
        "schemes": schemes,
        "top_hosts": top_hosts,
    }


router = APIRouter(prefix="/api")


@router.get("/unauth-access/url-scheme")
def unauth_access_url_scheme(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return URL scheme, server, source, and host aggregates."""
    return build_unauth_access_url_scheme_report(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    testing_session.add_all(
        [
            McpUnauthAccess(
                server_id="server-a",
                url="https://a.example",
                unauth_access=True,
                source="contract",
            ),
            McpUnauthAccess(
                server_id="server-b",
                url="http://b.example",
                unauth_access=True,
                source="contract",
            ),
            McpUnauthAccess(
                server_id="server-c",
                url="wss://c.example",
                unauth_access=True,
                source="contract",
            ),
            McpUnauthAccess(
                server_id="server-d",
                url="https://a.example",
                unauth_access=True,
                source="contract",
            ),
            McpUnauthAccess(
                server_id="server-e",
                url="https://d.example",
                unauth_access=True,
                source="contract",
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/unauth-access/url-scheme")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 5
        scheme_counts = {
            item["scheme"]: item["rows"] for item in payload["schemes"]
        }
        assert scheme_counts["https"] == 3
        assert scheme_counts["http"] == 1
        assert payload["top_hosts"][0] == {"host": "a.example", "count": 2}

    print("PASS")