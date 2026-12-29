"""Data and computation layer for the registry name-length band service."""

from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401
from app.models import McpServerRegistry


NAME_LENGTH_BANDS = ("terse", "standard", "verbose")


def band_name(name: Optional[str]) -> Optional[str]:
    """Return the name-length band, or None for a NULL or empty name."""
    if name is None:
        return None

    cleaned = name.strip()
    if not cleaned:
        return None

    length = len(cleaned)
    if length <= 24:
        return "terse"
    if length <= 60:
        return "standard"
    return "verbose"


def _missing_table(error: DBAPIError) -> bool:
    """Recognise a missing-table error without hiding unrelated database errors."""
    original = error.orig
    state = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if state == "42P01":
        return True

    message = str(original).lower()
    return any(
        marker in message
        for marker in ("does not exist", "no such table", "undefined table")
    )


def registry_name_length_bands(db: Session) -> Dict[str, object]:
    """Compute name-length bands from the real registry table."""
    try:
        rows = db.execute(
            select(
                McpServerRegistry.server_id,
                McpServerRegistry.name,
                McpServerRegistry.registry_source,
                McpServerRegistry.risk_tier,
            )
        ).all()
    except DBAPIError as error:
        if _missing_table(error):
            return {"total": 0, "bands": [], "unnamed": 0}
        raise

    counts = {band: 0 for band in NAME_LENGTH_BANDS}
    sources = {band: set() for band in NAME_LENGTH_BANDS}
    unnamed = 0

    for _server_id, name, registry_source, _risk_tier in rows:
        band = band_name(name)
        if band is None:
            unnamed += 1
            continue

        counts[band] += 1
        if registry_source is not None:
            sources[band].add(registry_source)

    bands = [
        {
            "band": band,
            "count": counts[band],
            "sources": len(sources[band]),
        }
        for band in NAME_LENGTH_BANDS
    ]

    return {
        "total": len(rows),
        "bands": bands,
        "unnamed": unnamed,
    }


if __name__ == "__main__":
    assert band_name(None) is None
    assert band_name("   ") is None
    assert band_name("a" * 24) == "terse"
    assert band_name("a" * 25) == "standard"
    assert band_name("a" * 60) == "standard"
    assert band_name("a" * 61) == "verbose"
    print("PASS")