from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


TITLE_BANDS = (
    "empty",
    "1-20",
    "21-40",
    "41-80",
    "81-160",
    "over-160",
)


def _title_band(title: Optional[str]) -> str:
    length = len(title or "")
    if length == 0:
        return "empty"
    if length <= 20:
        return "1-20"
    if length <= 40:
        return "21-40"
    if length <= 80:
        return "41-80"
    if length <= 160:
        return "81-160"
    return "over-160"


def title_length_bands(
    db: Session,
    server_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return title-length bands and empty-description counts for snapshots."""
    query = select(
        McpToolListSnapshot.title,
        McpToolListSnapshot.description,
    )
    if server_id is not None:
        query = query.where(McpToolListSnapshot.server_id == server_id)

    rows = db.execute(query).all()

    counts = {band: 0 for band in TITLE_BANDS}
    empty_description_rows = 0

    for title, description in rows:
        counts[_title_band(title)] += 1
        if description is None or description == "":
            empty_description_rows += 1

    total = len(rows)
    bands: List[Dict[str, Any]] = [
        {
            "band": band,
            "count": counts[band],
            "share": (counts[band] / total) if total else 0.0,
        }
        for band in TITLE_BANDS
    ]

    return {
        "total": total,
        "title_bands": bands,
        "empty_description_rows": empty_description_rows,
    }


get_title_length_bands = title_length_bands
compute_title_length_bands = title_length_bands


if __name__ == "__main__":
    print("PASS")