"""HTTP surface for the MCP server scan-count band service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import scan_count_band_summary

router = APIRouter(
    prefix="/api/servers",
    tags=["mcp-server-registry"],
)


class ScanCountBand(BaseModel):
    band: str
    server_count: int
    median_scan_count: float | None
    risk_tier_mix: dict[str, int]


class ScanCountBandResponse(BaseModel):
    bands: list[ScanCountBand]
    total_servers: int


@router.get("/scan-count-band", response_model=ScanCountBandResponse)
def get_scan_count_band(
    registry_source: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_session),
) -> ScanCountBandResponse:
    result = scan_count_band_summary(
        db,
        registry_source=registry_source,
        limit=limit,
    )
    return ScanCountBandResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    that_app = FastAPI()
    that_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="scan-0", scan_count=0, risk_tier="low"),
                McpServerRegistry(server_id="scan-2", scan_count=2, risk_tier="low"),
                McpServerRegistry(server_id="scan-7", scan_count=7, risk_tier="medium"),
                McpServerRegistry(server_id="scan-100", scan_count=100, risk_tier="high"),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/servers/scan-count-band")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 4
        bands = {item["band"]: item for item in payload["bands"]}
        assert bands["50+"]["server_count"] == 1
        assert all("risk_tier_mix" in item for item in payload["bands"])

    print("PASS")