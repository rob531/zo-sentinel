"""HTTP surface for registry description-length band reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import description_length_bands

router = APIRouter(prefix="/api", tags=["registry-description-length-band"])


class DescriptionLengthBand(BaseModel):
    band: str
    label: str
    count: int
    insufficient_count: int


class DescriptionLengthBandResponse(BaseModel):
    bands: list[DescriptionLengthBand]
    servers: int
    missing_description: int


@router.get(
    "/registry/description-length-band",
    response_model=DescriptionLengthBandResponse,
)
def get_description_length_bands(
    db: Session = Depends(get_session),
) -> DescriptionLengthBandResponse:
    data = description_length_bands(db)
    return DescriptionLengthBandResponse(**data)