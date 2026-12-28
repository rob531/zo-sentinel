"""HTTP surface for the registry scan-count band profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import scan_count_band_profile

router = APIRouter(prefix="/api", tags=["registry"])


class ScanCountBand(BaseModel):
    band: str
    count: int
    by_source: dict[str, int]


class ScanCountBandProfileResponse(BaseModel):
    bands: list[ScanCountBand]
    total: int
    unscanned: int


@router.get(
    "/registry/scan-count-bands",
    response_model=ScanCountBandProfileResponse,
)
def get_scan_count_bands(
    db: Session = Depends(get_session),
) -> ScanCountBandProfileResponse:
    profile = scan_count_band_profile(db)
    return ScanCountBandProfileResponse(**profile)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="scan-0",
                    name="scan-0",
                    registry_source="seed-a",
                    scan_count=0,
                ),
                McpServerRegistry(
                    server_id="scan-1",
                    name="scan-1",
                    registry_source="seed-b",
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="scan-5",
                    name="scan-5",
                    registry_source="seed-a",
                    scan_count=5,
                ),
                McpServerRegistry(
                    server_id="scan-12",
                    name="scan-12",
                    registry_source="seed-b",
                    scan_count=12,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-count-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["unscanned"] == 1
        counts = {band["band"]: band["count"] for band in payload["bands"]}
        assert counts["0"] == 1
        assert counts["1"] == 1
        assert counts["2-3"] == 0
        assert counts["4-9"] == 1
        assert counts["10+"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()