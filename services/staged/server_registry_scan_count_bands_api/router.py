"""HTTP surface for scan-count band reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import scan_count_bands

router = APIRouter(prefix="/api/registry", tags=["server-registry"])


class ScanCountBand(BaseModel):
    band: str
    count: int
    by_tier: dict[str, int]


class ScanCountBandsResponse(BaseModel):
    total_servers: int
    bands: list[ScanCountBand]


@router.get("/scan-count-bands", response_model=ScanCountBandsResponse)
def get_scan_count_bands(
    db: Session = Depends(get_session),
) -> ScanCountBandsResponse:
    result = scan_count_bands(db)
    return ScanCountBandsResponse(
        total_servers=result["total_servers"],
        bands=result["bands"],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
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

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="scan-band-0",
                    name="scan-band-0",
                    scan_count=0,
                    registry_source="test",
                    risk_tier="tier-a",
                ),
                McpServerRegistry(
                    server_id="scan-band-1",
                    name="scan-band-1",
                    scan_count=1,
                    registry_source="test",
                    risk_tier="tier-b",
                ),
                McpServerRegistry(
                    server_id="scan-band-2",
                    name="scan-band-2",
                    scan_count=5,
                    registry_source="test",
                    risk_tier="tier-c",
                ),
                McpServerRegistry(
                    server_id="scan-band-3",
                    name="scan-band-3",
                    scan_count=12,
                    registry_source="test",
                    risk_tier="tier-d",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-count-bands")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_servers"] == 4, payload
        counts = {band["band"]: band["count"] for band in payload["bands"]}
        assert counts["0"] == 1, payload
        assert counts["10+"] == 1, payload

    print("PASS")