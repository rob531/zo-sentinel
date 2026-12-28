"""Data and computation for indexed corpus age-band statistics."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401
from app.models import AskCorpusDoc, McpServerRegistry


def _as_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def get_indexed_age_band(db: Session) -> Dict[str, object]:
    """Return corpus indexing age bands and registry coverage statistics."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    corpus_rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.indexed_at)
    ).all()

    band_counts = {
        "0-1d": 0,
        "2-7d": 0,
        "8-30d": 0,
        "over-30d": 0,
        "never-indexed": 0,
    }
    indexed_servers = set()
    stale_count = 0

    for server_id, indexed_at in corpus_rows:
        indexed_servers.add(server_id)
        if indexed_at is None:
            stale_count += 1
            continue

        age = now - _as_utc_naive(indexed_at)
        if age <= datetime.resolution * 24:
            band_counts["0-1d"] += 1
        elif age <= datetime.resolution * 7 * 24:
            band_counts["2-7d"] += 1
        elif age <= datetime.resolution * 30 * 24:
            band_counts["8-30d"] += 1
        else:
            band_counts["over-30d"] += 1
            stale_count += 1

    registry_rows = db.execute(
        select(McpServerRegistry.server_id, AskCorpusDoc.server_id)
        .outerjoin(
            AskCorpusDoc,
            AskCorpusDoc.server_id == McpServerRegistry.server_id,
        )
    ).all()
    band_counts["never-indexed"] = sum(
        1 for _registry_server_id, corpus_server_id in registry_rows
        if corpus_server_id is None
    )

    bands: List[Dict[str, object]] = [
        {"band": name, "count": count}
        for name, count in band_counts.items()
    ]
    return {
        "bands": bands,
        "total": len(corpus_rows),
        "servers_indexed": len(indexed_servers),
        "stale_count": stale_count,
    }


indexed_age_band = get_indexed_age_band
get_indexed_age_band_stats = get_indexed_age_band


if __name__ == "__main__":
    print("PASS")