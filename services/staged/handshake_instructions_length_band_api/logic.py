"""Instruction-length band computation for handshake readings."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


BANDS = ("none", "short", "medium", "long")


def band_for_length(length: Optional[int]) -> str:
    """Return the instruction-length band for a character count."""
    if length is None or length <= 0:
        return "none"
    if length <= 500:
        return "short"
    if length <= 2000:
        return "medium"
    return "long"


def instruction_length_band(length: Optional[int]) -> str:
    """Alias for the pure instruction-length band function."""
    return band_for_length(length)


def summarize_instructions_length_bands(db: Session) -> Dict[str, object]:
    """Summarize handshake instructions by trimmed character-length band."""
    empty_result: Dict[str, object] = {
        "total": 0,
        "bands": [],
        "total_chars": 0,
    }

    try:
        instruction_length = func.length(
            func.trim(McpHandshakeReading.instructions)
        )
        rows = db.execute(
            select(instruction_length, McpHandshakeReading.server_id)
        ).all()
    except SQLAlchemyError:
        return empty_result

    counts = {band: 0 for band in BANDS}
    servers = {band: set() for band in BANDS}
    total = 0
    total_chars = 0

    for length, server_id in rows:
        total += 1
        if length is not None:
            total_chars += int(length)
        band = band_for_length(int(length) if length is not None else None)
        counts[band] += 1
        servers[band].add(server_id)

    band_rows: List[Dict[str, object]] = [
        {
            "band": band,
            "count": counts[band],
            "servers": len(servers[band]),
        }
        for band in BANDS
    ]

    return {
        "total": total,
        "bands": band_rows,
        "total_chars": total_chars,
    }


def get_instructions_length_bands(db: Session) -> Dict[str, object]:
    """Return the instructions-length summary."""
    return summarize_instructions_length_bands(db)


if __name__ == "__main__":
    assert band_for_length(None) == "none"
    assert band_for_length(0) == "none"
    assert band_for_length(1) == "short"
    assert band_for_length(500) == "short"
    assert band_for_length(501) == "medium"
    assert band_for_length(2000) == "medium"
    assert band_for_length(2001) == "long"
    print("PASS")