"""Data and computation layer for URL-host ranking over the server registry."""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _host_from_url(url: str) -> str:
    value = url.strip()
    if "://" in value:
        value = value.split("://", 1)[1]
    host = value.split("/", 1)[0]
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    return host.lower()


def get_url_hosts_top(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return the highest-count URL hosts and their registry risk-tier counts."""
    limit = max(0, min(int(limit), 200))
    rows = db.execute(
        select(McpServerRegistry.url, McpServerRegistry.risk_tier)
    ).all()

    hosts: Dict[str, Dict[str, Any]] = {}
    excluded_null_url = 0
    total_servers = 0

    for url, risk_tier in rows:
        if url is None or not str(url).strip():
            excluded_null_url += 1
            continue

        total_servers += 1
        host = _host_from_url(str(url))
        entry = hosts.setdefault(host, {"host": host, "servers": 0, "risk_tiers": {}})
        entry["servers"] += 1
        tier = str(risk_tier) if risk_tier is not None else "unknown"
        entry["risk_tiers"][tier] = entry["risk_tiers"].get(tier, 0) + 1

    ordered = sorted(hosts.values(), key=lambda item: (-item["servers"], item["host"]))
    return {
        "hosts": ordered[:limit],
        "total_servers": total_servers,
        "excluded_null_url": excluded_null_url,
    }


# Compatibility names for the service router and its contract tests.
get_url_host_top = get_url_hosts_top
get_top_url_hosts = get_url_hosts_top
url_hosts_top = get_url_hosts_top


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
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="host-a-1", url="https://alpha.example/path"),
                McpServerRegistry(server_id="host-b-1", url="http://beta.example"),
                McpServerRegistry(server_id="host-a-2", url="https://user:pass@ALPHA.example/other"),
                McpServerRegistry(server_id="null-url", url=None),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/url-hosts/top")
    def url_hosts_top_endpoint(limit: int = 25, db: Session = Depends(get_session)):
        return get_url_hosts_top(db, limit)

    response = TestClient(that_app).get("/api/registry/url-hosts/top")
    assert response.status_code == 200
    payload = response.json()
    assert payload["hosts"][0]["host"] == "alpha.example"
    assert payload["hosts"][0]["servers"] == 2
    assert payload["excluded_null_url"] == 1
    assert payload["hosts"][0]["servers"] >= payload["hosts"][1]["servers"]
    print("PASS")