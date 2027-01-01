"""logic.py -- data/computation layer for freshness_payload_size_profile_api.

Provides utilities to measure JSON payload sizes stored in FreshnessStat rows
and to summarise them per surface.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FreshnessStat


def payload_bytes(payload: Any) -> int:
    """Return the size in bytes of a JSON‑serialisable payload."""
    return len(json.dumps(payload).encode("utf-8"))


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise payload size statistics per surface.

    Expected row keys: ``surface``, ``payload``, ``computed_at``.
    """
    agg: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"rows": 0, "total_bytes": 0, "max_bytes": 0, "last_computed_at": None}
    )
    for row in rows:
        surface = row["surface"]
        payload = row["payload"]
        computed_at = row["computed_at"]
        size = payload_bytes(payload)

        data = agg[surface]
        data["rows"] += 1
        data["total_bytes"] += size
        data["max_bytes"] = max(data["max_bytes"], size)
        if data["last_computed_at"] is None or computed_at > data["last_computed_at"]:
            data["last_computed_at"] = computed_at

    surfaces = []
    for surface, data in agg.items():
        avg = data["total_bytes"] // data["rows"] if data["rows"] else 0
        surfaces.append(
            {
                "surface": surface,
                "rows": data["rows"],
                "avg_bytes": avg,
                "max_bytes": data["max_bytes"],
                "last_computed_at": data["last_computed_at"].isoformat()
                if data["last_computed_at"]
                else None,
            }
        )

    surface_count = len(surfaces)
    largest = max(surfaces, key=lambda s: s["max_bytes"], default=None)
    return {
        "surfaces": surfaces,
        "surface_count": surface_count,
        "largest_surface": largest["surface"] if largest else None,
    }


if __name__ == "__main__":
    # Self‑test using an in‑memory SQLite DB and FastAPI dependency override.
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker, Session
    from app.db import get_session

    engine = create_engine("sqlite:///:memory:", future=True)
    FreshnessStat.__table__.metadata.create_all(engine)

    TestSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    def get_test_session() -> Session:
        with TestSessionLocal() as sess:
            yield sess

    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session

    # Seed two surfaces with differing payload sizes.
    with TestSessionLocal() as sess:
        small = FreshnessStat(
            surface="small_surface",
            payload={"a": 1},
            compute_seconds=0.0,
        )
        large = FreshnessStat(
            surface="large_surface",
            payload={"a": list(range(1000))},
            compute_seconds=0.0,
        )
        sess.add_all([small, large])
        sess.commit()

    # Retrieve rows for summarisation.
    with TestSessionLocal() as sess:
        rows = sess.execute(
            select(FreshnessStat.surface, FreshnessStat.payload, FreshnessStat.computed_at)
        ).all()
        rows_dicts = [
            {"surface": r[0], "payload": r[1], "computed_at": r[2]} for r in rows
        ]

    result = summarise(rows_dicts)

    assert result["surface_count"] == 2
    assert result["largest_surface"] == "large_surface"
    for surf in result["surfaces"]:
        assert isinstance(surf["avg_bytes"], int) and surf["avg_bytes"] > 0
        assert isinstance(surf["max_bytes"], int) and surf["max_bytes"] > 0

    print("PASS")