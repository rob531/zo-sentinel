"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting and delegates snapshot aggregation to the
service logic module.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot

try:
    from .logic import param_count_bands
except ImportError:
    from .logic import get_param_count_bands as param_count_bands


router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)

_BANDS = ["0", "1-2", "3-5", "6-10", ">10"]


class ParamCountBandRow(BaseModel):
    band: str
    snapshots: int
    servers: int
    tools: int


class ParamCountBandsResponse(BaseModel):
    bands: list[str]
    rows: list[ParamCountBandRow]


@router.get("/param-count-bands", response_model=ParamCountBandsResponse)
def get_param_count_bands(
    db: Session = Depends(get_session),
) -> ParamCountBandsResponse:
    result: Any = param_count_bands(db)

    if isinstance(result, dict):
        raw_rows = result.get("rows", [])
    else:
        raw_rows = result

    rows_by_band: dict[str, ParamCountBandRow] = {
        band: ParamCountBandRow(band=band, snapshots=0, servers=0, tools=0)
        for band in _BANDS
    }

    if isinstance(raw_rows, dict):
        raw_rows = [
            {"band": band, **values}
            for band, values in raw_rows.items()
            if isinstance(values, dict)
        ]

    for raw_row in raw_rows:
        row = ParamCountBandRow.model_validate(raw_row)
        rows_by_band[row.band] = row

    return ParamCountBandsResponse(
        bands=_BANDS,
        rows=[rows_by_band[band] for band in _BANDS],
    )


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="self-test-server",
                    read_date=now,
                    tool_name="self-test-tool-0",
                    param_names=[],
                ),
                McpToolListSnapshot(
                    server_id="self-test-server",
                    read_date=now,
                    tool_name="self-test-tool-1",
                    param_names=["a"],
                ),
                McpToolListSnapshot(
                    server_id="self-test-server",
                    read_date=now,
                    tool_name="self-test-tool-3",
                    param_names=["a", "b", "c"],
                ),
                McpToolListSnapshot(
                    server_id="self-test-server",
                    read_date=now,
                    tool_name="self-test-tool-6",
                    param_names=["a", "b", "c", "d", "e", "f"],
                ),
                McpToolListSnapshot(
                    server_id="self-test-server",
                    read_date=now,
                    tool_name="self-test-tool-null",
                    param_names=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    response = TestClient(that_app).get("/api/tool-snapshots/param-count-bands")

    assert response.status_code == 200
    payload = response.json()
    assert payload["bands"] == ["0", "1-2", "3-5", "6-10", ">10"]
    assert sum(row["snapshots"] for row in payload["rows"]) == 5
    assert next(row for row in payload["rows"] if row["band"] == "0")["snapshots"] == 2
    assert {row["band"] for row in payload["rows"]} == set(payload["bands"])

    print("PASS")


if __name__ == "__main__":
    _self_test()