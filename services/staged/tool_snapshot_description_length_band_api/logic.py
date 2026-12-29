"""logic.py -- tool snapshot description-length band computation."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


def description_length_band(description: Optional[str]) -> str:
    """Return the documentation-depth band for a description."""
    length = len((description or "").strip())
    return band_for_description_length(length)


def band_for_description_length(length: int) -> str:
    """Return the documentation-depth band for a description length."""
    if length <= 0:
        return "empty"
    if length <= 80:
        return "thin"
    if length <= 240:
        return "medium"
    return "rich"


def tool_snapshot_description_length_bands(
    db: Session, limit: int = 500
) -> Dict[str, object]:
    """Compute description-length bands and the longest tool descriptions."""
    empty_response: Dict[str, object] = {
        "total": 0,
        "bands": [],
        "longest": [],
    }

    if limit <= 0:
        return empty_response

    try:
        rows = db.execute(
            select(
                McpToolListSnapshot.tool_name,
                McpToolListSnapshot.server_id,
                func.coalesce(
                    func.length(func.trim(McpToolListSnapshot.description)), 0
                ).label("description_length"),
            )
            .order_by(
                McpToolListSnapshot.observed_at.desc(),
                McpToolListSnapshot.id.desc(),
            )
            .limit(limit)
        ).all()
    except SQLAlchemyError:
        return empty_response

    counts = {band: 0 for band in ("empty", "thin", "medium", "rich")}
    servers = {band: set() for band in counts}
    longest: List[Dict[str, object]] = []

    for tool_name, server_id, description_length in rows:
        length = int(description_length or 0)
        band = band_for_description_length(length)
        counts[band] += 1
        servers[band].add(server_id)
        longest.append(
            {
                "tool_name": tool_name,
                "server_id": server_id,
                "length": length,
            }
        )

    longest.sort(key=lambda item: (-int(item["length"]), str(item["tool_name"])))

    return {
        "total": len(rows),
        "bands": [
            {
                "band": band,
                "count": counts[band],
                "servers": len(servers[band]),
            }
            for band in ("empty", "thin", "medium", "rich")
        ],
        "longest": longest[:10],
    }


# Keep a concise alias for callers that use the shorter service name.
compute_description_length_bands = tool_snapshot_description_length_bands


if __name__ == "__main__":
    assert description_length_band("") == "empty"
    assert description_length_band("x") == "thin"
    assert description_length_band("x" * 81) == "medium"
    assert description_length_band("x" * 241) == "rich"
    print("PASS")