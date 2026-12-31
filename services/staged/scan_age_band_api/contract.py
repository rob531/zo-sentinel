from datetime import datetime, timedelta
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry
from services.staged.scan_age_band_api.router import router


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        bind=engine,
    )

    registry_table = McpServerRegistry.__table__
    registry_table.create(bind=engine)

    now = datetime.utcnow()
    seeded_rows = [
        {"server_id": "contract-never-scanned", "last_scanned": None},
        {"server_id": "contract-now", "last_scanned": now},
        {"server_id": "contract-three-days", "last_scanned": now - timedelta(days=3)},
        {"server_id": "contract-ten-days", "last_scanned": now - timedelta(days=10)},
        {"server_id": "contract-sixty-days", "last_scanned": now - timedelta(days=60)},
    ]

    with engine.begin() as connection:
        connection.execute(registry_table.insert(), seeded_rows)

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(test_app) as client:
            response = client.get("/api/servers/scan-age-bands")
            assert response.status_code == 200, response.text

            payload = response.json()
            assert payload["total"] == 5
            assert payload["never_scanned"] == 1
            assert payload["stale_over_30d"] == 1
            assert isinstance(payload["stale_pct"], (int, float))
            assert len(payload["bands"]) == 5
            assert any(band["count"] == 1 for band in payload["bands"])
            assert {band["band"] for band in payload["bands"]} == {
                "never_scanned",
                "under_1d",
                "d1_7",
                "d7_30",
                "over_30d",
            }
    finally:
        test_app.dependency_overrides.clear()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _run_self_test()