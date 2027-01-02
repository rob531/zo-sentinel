"""Data and computation layer for description-length band analytics."""

from __future__ import annotations

from statistics import median
from typing import Dict, List

from sqlalchemy import bindparam, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BAND_NAMES = ("0", "1-50", "51-200", "201-500", "501-1000", "1001+")


def description_length_bands(db: Session) -> Dict[str, object]:
    """Return description-length bands, coverage, median length, and total size."""
    description_length = func.char_length(McpServerRegistry.description)

    band_expression = case(
        (description_length == bindparam("band_zero", 0), "0"),
        (
            description_length.between(
                bindparam("band_1_min", 1), bindparam("band_1_max", 50)
            ),
            "1-50",
        ),
        (
            description_length.between(
                bindparam("band_2_min", 51), bindparam("band_2_max", 200)
            ),
            "51-200",
        ),
        (
            description_length.between(
                bindparam("band_3_min", 201), bindparam("band_3_max", 500)
            ),
            "201-500",
        ),
        (
            description_length.between(
                bindparam("band_4_min", 501), bindparam("band_4_max", 1000)
            ),
            "501-1000",
        ),
        (description_length >= bindparam("band_5_min", 1001), "1001+"),
        else_="missing",
    ).label("description_length_band")

    band_rows = db.execute(
        select(band_expression, func.count().label("server_count"))
        .where(McpServerRegistry.description.is_not(None))
        .group_by(band_expression)
    ).all()

    counts = {band: 0 for band in BAND_NAMES}
    for band, count in band_rows:
        if band in counts:
            counts[band] = int(count)

    length_rows = db.execute(
        select(description_length.label("description_length"))
        .where(McpServerRegistry.description.is_not(None))
        .order_by(description_length)
    ).all()
    lengths: List[int] = [int(row.description_length) for row in length_rows]

    missing = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(McpServerRegistry.description.is_(None))
        ).scalar_one()
    )

    server_count = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry)
        ).scalar_one()
    )

    median_length = int(median(lengths)) if lengths else 0
    denominator = server_count or 1

    return {
        "bands": [
            {
                "band": band,
                "count": counts[band],
                "share": float(counts[band] / denominator),
            }
            for band in BAND_NAMES
        ],
        "missing": missing,
        "median_length": median_length,
        "server_count": server_count,
    }


compute_description_length_bands = description_length_bands
get_description_length_bands = description_length_bands


def _self_test() -> None:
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
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-empty",
                    description="",
                    registry_source="self-test",
                ),
                McpServerRegistry(
                    server_id="self-test-medium",
                    description="x" * 30,
                    registry_source="self-test",
                ),
                McpServerRegistry(
                    server_id="self-test-long",
                    description="x" * 120,
                    registry_source="self-test",
                ),
                McpServerRegistry(
                    server_id="self-test-null",
                    description=None,
                    registry_source="self-test",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/description-length-bands")
    def description_length_bands_endpoint(db: Session = Depends(get_session)):
        return description_length_bands(db)

    with TestClient(that_app) as client:
        response = client.get("/api/registry/description-length-bands")
        assert response.status_code == 200
        payload = response.json()

    bands = {band["band"]: band["count"] for band in payload["bands"]}
    assert bands["0"] == 1
    assert payload["missing"] == 1
    assert payload["server_count"] == 4
    assert payload["median_length"] == 30
    print("PASS")


if __name__ == "__main__":
    _self_test()