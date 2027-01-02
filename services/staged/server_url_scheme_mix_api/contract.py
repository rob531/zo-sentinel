from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="url-scheme-https-1",
                name="HTTPS One",
                url="https://example.com/one",
                registry_source="pypi",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="url-scheme-https-2",
                name="HTTPS Two",
                url="https://example.com/two",
                registry_source="npm",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="url-scheme-http-1",
                name="HTTP One",
                url="http://example.com/insecure",
                registry_source="npm",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="url-scheme-npm-1",
                name="NPM One",
                url="npm://example.com/package",
                registry_source="npm",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="url-scheme-missing-1",
                name="Missing URL",
                url=None,
                registry_source="pypi",
                risk_tier="LOW",
            ),
        ]
    )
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
    response = client.get("/api/servers/url-schemes")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 5, body
    buckets = {bucket["scheme"]: bucket["count"] for bucket in body["buckets"]}
    assert buckets.get("https") == 2, body
    assert body["insecure_http_servers"] == 1, body
    assert body["missing_url_servers"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)