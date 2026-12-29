"""Data and computation layer for the description-length band API."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BAND_SPECS = (
    ("0", "0 (missing)"),
    ("1-80", "1-80 characters"),
    ("81-240", "81-240 characters"),
    ("241-600", "241-600 characters"),
    (">600", ">600 characters"),
)


def _band_for_length(length: int) -> str:
    if length <= 0:
        return "0"
    if length <= 80:
        return "1-80"
    if length <= 240:
        return "81-240"
    if length <= 600:
        return "241-600"
    return ">600"


def get_description_length_band(db: Session) -> Dict[str, Any]:
    """Return registry description-length bands and INSUFFICIENT verdict counts."""
    rows = db.execute(
        select(
            func.length(McpServerRegistry.description),
            McpServerRegistry.verdict,
        )
    ).all()

    counts = {band: 0 for band, _ in _BAND_SPECS}
    insufficient_counts = {band: 0 for band, _ in _BAND_SPECS}
    missing_description = 0

    for description_length, verdict in rows:
        length = int(description_length or 0)
        band = _band_for_length(length)
        counts[band] += 1
        if band == "0":
            missing_description += 1
        if verdict == "INSUFFICIENT":
            insufficient_counts[band] += 1

    bands = [
        {
            "band": band,
            "label": label,
            "count": counts[band],
            "insufficient_count": insufficient_counts[band],
        }
        for band, label in _BAND_SPECS
    ]

    return {
        "bands": bands,
        "servers": len(rows),
        "missing_description": missing_description,
    }


def description_length_band_summary(db: Session) -> Dict[str, Any]:
    """Compatibility name for the description-length band summary."""
    return get_description_length_band(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="length-0",
                    name="Missing description",
                    description="",
                    verdict="INSUFFICIENT",
                ),
                McpServerRegistry(
                    server_id="length-10",
                    name="Ten characters",
                    description="0123456789",
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="length-100",
                    name="One hundred characters",
                    description="x" * 100,
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="length-300",
                    name="Three hundred characters",
                    description="x" * 300,
                    verdict="PASS",
                ),
                McpServerRegistry(
                    server_id="length-700",
                    name="Seven hundred characters",
                    description="x" * 700,
                    verdict="PASS",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/registry/description-length-band")
    def description_length_band_endpoint(db: Session = Depends(get_session)):
        return get_description_length_band(db)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/registry/description-length-band"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["bands"]) == 5
    assert payload["servers"] == 5
    assert payload["missing_description"] == 1
    assert any(
        band["band"] == ">600" and band["count"] == 1
        for band in payload["bands"]
    )
    print("PASS")