"""HTTP surface for registry scan-depth distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_scan_depth_distribution

router = APIRouter(prefix="/api/registry", tags=["registry"])


class ScanCountBucket(BaseModel):
    bucket: str
    count: int
    servers: list[str]


class RegistrySourceMix(BaseModel):
    registry_source: str
    count: int


class ScanDepthDistributionResponse(BaseModel):
    total_servers: int
    buckets: list[ScanCountBucket]
    unscanned_count: int
    source_mix: list[RegistrySourceMix]


@router.get("/scan-depth", response_model=ScanDepthDistributionResponse)
def get_scan_depth(
    registry_source: str | None = None,
    db: Session = Depends(get_session),
) -> ScanDepthDistributionResponse:
    distribution = get_scan_depth_distribution(db, registry_source=registry_source)
    return ScanDepthDistributionResponse(**distribution)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpServerRegistry.__table__.create(engine)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-0",
                    name="Zero scans",
                    registry_source="alpha",
                    scan_count=0,
                ),
                McpServerRegistry(
                    server_id="server-1",
                    name="One scan",
                    registry_source="alpha",
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Three scans",
                    registry_source="beta",
                    scan_count=3,
                ),
                McpServerRegistry(
                    server_id="server-12",
                    name="Twelve scans",
                    registry_source="beta",
                    scan_count=12,
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-depth")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_servers"] == 4
        assert payload["unscanned_count"] == 1
        bucket_10_plus = next(
            bucket for bucket in payload["buckets"] if bucket["bucket"] == "10+"
        )
        assert bucket_10_plus["count"] == 1
        assert "server-12" in bucket_10_plus["servers"]
        assert len(payload["source_mix"]) == 2

    print("PASS")