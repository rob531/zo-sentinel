from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add(McpServerRegistry(server_id="srv-a", name="A", registry_source="source-a", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv-b", name="B", registry_source="source-b", risk_tier="LOW"))
    session.add(VulnLink(id=1, advisory_id="adv-1", server_id="srv-a", match_basis="exact", match_value="CVE-1", match_confidence=1.0, linked_at=now - timedelta(days=0.5)))
    session.add(VulnLink(id=2, advisory_id="adv-2", server_id="srv-a", match_basis="exact", match_value="CVE-2", match_confidence=1.0, linked_at=now - timedelta(days=2)))
    session.add(VulnLink(id=3, advisory_id="adv-3", server_id="srv-a", match_basis="exact", match_value="CVE-3", match_confidence=1.0, linked_at=now - timedelta(days=10)))
    session.add(VulnLink(id=4, advisory_id="adv-4", server_id="srv-b", match_basis="exact", match_value="CVE-4", match_confidence=1.0, linked_at=now - timedelta(days=45)))
    session.add(VulnLink(id=5, advisory_id="adv-5", server_id="srv-b", match_basis="exact", match_value="CVE-5", match_confidence=1.0, linked_at=now - timedelta(days=200)))
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/vuln-links/freshness")
    assert response.status_code == 200, response.text
    body = response.json()

    buckets = {item["bucket"]: item["link_count"] for item in body["buckets"]}
    assert sum(buckets.values()) == 5, body
    assert buckets.get("0-1d") == 1, body
    assert buckets.get("1-7d") == 1, body
    assert buckets.get("7-30d") == 1, body
    assert buckets.get("30-90d") == 1, body
    assert buckets.get(">90d") == 1, body

    sources = {
        item["registry_source"]: {
            "recent_link_count": item["recent_link_count"],
            "total_link_count": item["total_link_count"],
        }
        for item in body["by_source"]
    }
    assert sources["source-a"]["recent_link_count"] == 3, body
    assert sources["source-a"]["total_link_count"] == 3, body
    assert sources["source-b"]["recent_link_count"] == 0, body
    assert sources["source-b"]["total_link_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)