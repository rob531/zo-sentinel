"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` and delegates parameter-count band aggregation to the real
SQLAlchemy data layer in `logic.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_param_count_bands

router = APIRouter(prefix="/api/tools/params", tags=["tools"])

_BAND_LIMITS = {
    "0": (0, 0),
    "1": (1, 1),
    "2-3": (2, 3),
    "4-7": (4, 7),
    "8+": (8, None),
}


class ParamCountBand(BaseModel):
    band: str
    count: int
    min_params: int | None
    max_params: int | None


class ParamCountBandsResponse(BaseModel):
    bands: list[ParamCountBand]
    total_tool_rows: int
    total_distinct_servers: int


@router.get("/count-bands", response_model=ParamCountBandsResponse)
def count_param_bands(db: Session = Depends(get_session)) -> ParamCountBandsResponse:
    result = tool_param_count_bands(db)
    raw_bands = result.get("bands", [])

    if isinstance(raw_bands, dict):
        band_items = [
            {"band": band, "count": count}
            for band, count in raw_bands.items()
        ]
    else:
        band_items = list(raw_bands)

    counts = {item["band"]: item for item in band_items}
    bands: list[ParamCountBand] = []
    for band, (minimum, maximum) in _BAND_LIMITS.items():
        item = counts.get(band, {})
        bands.append(
            ParamCountBand(
                band=band,
                count=int(item.get("count", 0)),
                min_params=item.get("min_params", minimum),
                max_params=item.get("max_params", maximum),
            )
        )

    return ParamCountBandsResponse(
        bands=bands,
        total_tool_rows=int(result.get("total_tool_rows", 0)),
        total_distinct_servers=int(result.get("total_distinct_servers", 0)),
    )


if __name__ == "__main__":
    from datetime import date

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        for index, (server_id, tool_name, params) in enumerate(
            [
                ("server-0", "tool-0", []),
                ("server-1", "tool-1", ["a"]),
                ("server-2", "tool-2", ["a", "b", "c"]),
                ("server-3", "tool-3", ["a", "b", "c", "d", "e", "f", "g", "h", "i"]),
            ],
            start=1,
        ):
            db.add(
                McpToolListSnapshot(
                    id=index,
                    read_date=date.today(),
                    server_id=server_id,
                    tool_name=tool_name,
                    param_names=params,
                )
            )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/tools/params/count-bands")
    assert response.status_code == 200
    payload = response.json()
    band_map = {band["band"]: band for band in payload["bands"]}
    assert band_map["8+"]["count"] == 1
    assert band_map["2-3"]["count"] == 1
    assert set(band_map) == {"0", "1", "2-3", "4-7", "8+"}
    print("PASS")