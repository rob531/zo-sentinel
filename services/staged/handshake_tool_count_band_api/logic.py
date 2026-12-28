"""Data and computation layer for the handshake tool-count band service."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import Integer, bindparam, case, func, literal, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


_BAND_ORDER = ("0", "1-5", "6-20", "21-50", "51+")


def get_tool_count_bands(db: Session) -> Dict[str, Any]:
    """Return tool-count band counts, shares, mean, and maximum."""
    tool_count = McpHandshakeReading.tool_count
    band = case(
        (tool_count == bindparam("band_zero", 0, type_=Integer), literal("0")),
        (
            tool_count.between(
                bindparam("band_one_low", 1, type_=Integer),
                bindparam("band_one_high", 5, type_=Integer),
            ),
            literal("1-5"),
        ),
        (
            tool_count.between(
                bindparam("band_six_low", 6, type_=Integer),
                bindparam("band_six_high", 20, type_=Integer),
            ),
            literal("6-20"),
        ),
        (
            tool_count.between(
                bindparam("band_twentyone_low", 21, type_=Integer),
                bindparam("band_twentyone_high", 50, type_=Integer),
            ),
            literal("21-50"),
        ),
        (
            tool_count >= bindparam("band_fiftyone", 51, type_=Integer),
            literal("51+"),
        ),
        else_=literal(None),
    )

    aggregate = db.execute(
        select(
            func.count().label("total_rows"),
            func.avg(tool_count).label("mean_tool_count"),
            func.max(tool_count).label("max_tool_count"),
        )
    ).one()
    total_rows = int(aggregate.total_rows or 0)
    mean_tool_count = float(aggregate.mean_tool_count or 0.0)
    max_tool_count = int(aggregate.max_tool_count or 0)

    grouped = db.execute(
        select(band.label("band"), func.count().label("count"))
        .where(band.is_not(None))
        .group_by(band)
    ).all()
    counts = {name: 0 for name in _BAND_ORDER}
    for band_name, count in grouped:
        if band_name in counts:
            counts[band_name] = int(count)

    bands: List[Dict[str, Any]] = [
        {
            "band": band_name,
            "count": counts[band_name],
            "share": counts[band_name] / total_rows if total_rows else 0.0,
        }
        for band_name in _BAND_ORDER
    ]

    return {
        "total_rows": total_rows,
        "mean_tool_count": mean_tool_count,
        "max_tool_count": max_tool_count,
        "bands": bands,
    }


tool_count_bands = get_tool_count_bands
compute_tool_count_bands = get_tool_count_bands
tool_count_band_summary = get_tool_count_bands


if __name__ == "__main__":
    from datetime import date, datetime, timezone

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
    test_session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpHandshakeReading.__table__.create(engine)

    with test_session_factory() as session:
        for index, count in enumerate((0, 3, 12, 40, 120), start=1):
            session.add(
                McpHandshakeReading(
                    id=index,
                    observed_at=datetime.now(timezone.utc),
                    read_date=date(2025, 1, 1),
                    server_id=f"seed-server-{index}",
                    tool_count=count,
                )
            )
        session.commit()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/handshake/tool-count-bands")
    def tool_count_bands_route(db: Session = Depends(get_session)):
        return get_tool_count_bands(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/tool-count-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 5
        assert next(item for item in payload["bands"] if item["band"] == "51+")["count"] == 1
        assert next(item for item in payload["bands"] if item["band"] == "1-5")["count"] == 1
        assert payload["max_tool_count"] == 120

    print("PASS")