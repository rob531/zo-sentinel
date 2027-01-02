from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import instruction_length_bands

router = APIRouter(
    prefix="/api",
    tags=["handshake"],
)


class InstructionLengthBand(BaseModel):
    band: str
    count: int


class LongestInstructionReading(BaseModel):
    server_id: str
    length: int


class InstructionLengthBandsResponse(BaseModel):
    total: int
    bands: list[InstructionLengthBand]
    longest: LongestInstructionReading
    median_length: float | int | None
    with_capabilities: int


@router.get(
    "/handshake/instruction-length-bands",
    response_model=InstructionLengthBandsResponse,
)
def get_instruction_length_bands(
    db: Session = Depends(get_session),
) -> InstructionLengthBandsResponse:
    return InstructionLengthBandsResponse(
        **instruction_length_bands(db)
    )