"""Acceptance self-test for the listing_lineage_api service."""
from __future__ import annotations

import sys


def _all_strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _all_strings(child)]
    if isinstance(value, list):
        return [item for child in value for item in _all_strings(child)]
    return []


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import (
        McpPackageProvenance,
        McpServerRegistry,
        VulnAdvisory,
        VulnLink,
    )

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for model in (
        McpServerRegistry,
        McpPackageProvenance,
        VulnAdvisory,
        VulnLink,
    ):
        model.__table__.create(engine, checkfirst=True)

    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )
    session = testing_session()
    session.add(
        McpPackageProvenance(
            server_id="srv-lineage-1",
            ecosystem="npm",
            package="@example/lineage-widget",
            package_version="1.2.3",
            listing_url="https://registry.example.org/@example/lineage-widget",
            repo_url="https://github.example.org/example/lineage-widget",
            attestation="sha256:lineage-attestation",
            trail=[
                {"stage": "listing", "value": "https://registry.example.org/@example/lineage-widget"},
                {"stage": "repository", "value": "https://github.example.org/example/lineage-widget"},
                {"stage": "package", "value": "@example/lineage-widget@1.2.3"},
                {"stage": "attestation", "value": "sha256:lineage-attestation"},
            ],
            source="registry_scan",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/lineage/srv-lineage-1")
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body, dict), body
        assert body.get("server_id") == "srv-lineage-1", body
        assert str(body.get("status", "")).upper() != "UNKNOWN", body

        values = _all_strings(body)
        assert "https://registry.example.org/@example/lineage-widget" in values, body
        assert "https://github.example.org/example/lineage-widget" in values, body
        assert "@example/lineage-widget" in values, body
        assert "1.2.3" in values, body
        assert "sha256:lineage-attestation" in values, body

        unknown = client.get("/api/lineage/srv-not-checked")
        assert unknown.status_code == 200, unknown.text
        unknown_body = unknown.json()
        assert isinstance(unknown_body, dict), unknown_body
        assert unknown_body.get("server_id") == "srv-not-checked", unknown_body
        assert str(unknown_body.get("status", "")).upper() == "UNKNOWN", unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)