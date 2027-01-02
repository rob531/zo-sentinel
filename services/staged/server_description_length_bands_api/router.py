"""HTTP surface for the description-length bands service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import description_length_bands

router = APIRouter(prefix="/api", tags=["registry"])


class DescriptionLengthBand(BaseModel):
    band: str
    count: int
    share: float


class DescriptionLengthBandsResponse(BaseModel):
    bands: list[DescriptionLengthBand]
    missing: int
    median_length: int
    server_count: int


@router.get(
    "/registry/description-length-bands",
    response_model=DescriptionLengthBandsResponse,
)
def get_description_length_bands(
    db: Session = Depends(get_session),
) -> DescriptionLengthBandsResponse:
    result = description_length_bands(db)
    return DescriptionLengthBandsResponse(
        bands=[DescriptionLengthBand.model_validate(band) for band in result["bands"]],
        missing=result["missing"],
        median_length=result["median_length"],
        server_count=result["server_count"],
    )


def _self_test() -> None:
    from fastapi import FastAPI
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
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()

    db.add_all(
        [
            McpServerRegistry(server_id="length-zero", description=""),
            McpServerRegistry(server_id="length-thirty", description="x" * 30),
            McpServerRegistry(server_id="length-one-hundred-twenty", description="x" * 120),
            McpServerRegistry(server_id="missing-description", description=None),
        ]
    )
    db.commit()
    seeded_count = 4

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(test_app) as client:
            response = client.get("/api/registry/description-length-bands")
        assert response.status_code == 200, response.text
        payload = response.json()
        band_counts = {band["band"]: band["count"] for band in payload["bands"]}
        assert band_counts["0"] == 1
        assert payload["missing"] == 1
        assert payload["server_count"] == seeded_count
    finally:
        db.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()