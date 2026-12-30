"""HTTP surface for handshake instruction profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import read_instructions_profile

router = APIRouter(prefix="/api", tags=["handshake_instructions_profile_api"])


class InstructionBucket(BaseModel):
    bucket: str
    servers: int


class InstructionLengthStats(BaseModel):
    min: int
    median: float
    p90: float
    max: int


class LongInstructionServer(BaseModel):
    server_id: str
    server_name: str | None = None
    chars: int
    tool_count: int | None = None


class InstructionsProfileResponse(BaseModel):
    days: int
    servers_with_instructions: int
    servers_total: int
    buckets: list[InstructionBucket]
    length_stats: InstructionLengthStats
    long_instruction_servers: list[LongInstructionServer]


@router.get("/handshake/instructions", response_model=InstructionsProfileResponse)
def get_handshake_instructions(
    days: int = Query(default=90),
    min_chars: int = Query(default=0),
    db: Session = Depends(get_session),
) -> InstructionsProfileResponse:
    days = max(1, min(365, days))
    min_chars = max(0, min_chars)
    return InstructionsProfileResponse(
        **read_instructions_profile(
            db,
            days=days,
            min_chars=min_chars,
            bucket_chars=2000,
        )
    )