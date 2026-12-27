"""HTTP surface for MCP tool snapshot parameter-count bands."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_count_band_histogram

router = APIRouter(prefix="/api", tags=["tools"])


class ParamCountBand(BaseModel):
    band: str
    servers: int
    tools: int


class ParamCountBandResponse(BaseModel):
    total_servers: int
    total_tool_rows: int
    bands: list[ParamCountBand]
    generated_at: datetime


def _normalise_bands(value: Any) -> list[ParamCountBand]:
    if isinstance(value, dict):
        bands: list[ParamCountBand] = []
        for band, counts in value.items():
            if isinstance(counts, int):
                bands.append(ParamCountBand(band=str(band), servers=counts, tools=0))
            else:
                bands.append(
                    ParamCountBand(
                        band=str(band),
                        servers=int(counts.get("servers", 0)),
                        tools=int(counts.get("tools", 0)),
                    )
                )
        return bands

    return [
        ParamCountBand(
            band=str(item["band"]),
            servers=int(item["servers"]),
            tools=int(item["tools"]),
        )
        for item in value
    ]


@router.get("/tools/param-count-band", response_model=ParamCountBandResponse)
def get_param_count_band(
    db: Session = Depends(get_session),
) -> ParamCountBandResponse:
    result = param_count_band_histogram(db)
    return ParamCountBandResponse(
        total_servers=int(result["total_servers"]),
        total_tool_rows=int(result["total_tool_rows"]),
        bands=_normalise_bands(result["bands"]),
        generated_at=result.get("generated_at") or datetime.now(timezone.utc),
    )