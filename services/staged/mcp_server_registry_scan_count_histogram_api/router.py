"""HTTP surface for the MCP server registry scan-count histogram."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import scan_count_histogram

router = APIRouter(prefix="/api", tags=["mcp-server-registry"])


class HistogramBand(BaseModel):
    band: str
    count: int
    pct: float


class SourceBand(BaseModel):
    registry_source: str
    band: str
    count: int


class ScanCountHistogramResponse(BaseModel):
    total_servers: int
    bands: list[HistogramBand]
    by_source: list[SourceBand]


@router.get(
    "/registry/scan-count-histogram",
    response_model=ScanCountHistogramResponse,
)
def get_scan_count_histogram(
    db: Session = Depends(get_session),
) -> ScanCountHistogramResponse:
    return ScanCountHistogramResponse(**scan_count_histogram(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    McpServerRegistry.__table__.create(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="scan-test-0",
                    name="never",
                    registry_source="seed",
                    scan_count=0,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="scan-test-1",
                    name="once",
                    registry_source="seed",
                    scan_count=1,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="scan-test-3",
                    name="low",
                    registry_source="seed",
                    scan_count=3,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="scan-test-10",
                    name="mid",
                    registry_source="seed",
                    scan_count=10,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="scan-test-40",
                    name="high",
                    registry_source="seed",
                    scan_count=40,
                    risk_tier="high",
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

    response = TestClient(test_app).get("/api/registry/scan-count-histogram")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 5
    bands = {item["band"]: item["count"] for item in payload["bands"]}
    assert bands["never_scanned"] == 1
    assert bands["high_21plus"] == 1
    print("PASS")