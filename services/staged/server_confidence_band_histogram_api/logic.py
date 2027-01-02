"""Confidence-band histogram logic for the server registry."""
from __future__ import annotations

from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = (
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
)


def confidence_band_histogram(db: Session) -> Dict[str, object]:
    """Return confidence-band counts for registry servers."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            McpServerRegistry.confidence,
            McpServerRegistry.last_assessed,
        )
    ).all()

    bands = {band: 0 for band in BANDS}
    by_tier: Dict[str, Dict[str, int]] = {}
    total_scored = 0
    unscored = 0

    for _server_id, _verdict, risk_tier, confidence, _last_assessed in rows:
        if confidence is None:
            unscored += 1
            continue

        value = float(confidence)
        if value <= 0.2:
            band = BANDS[0]
        elif value <= 0.4:
            band = BANDS[1]
        elif value <= 0.6:
            band = BANDS[2]
        elif value <= 0.8:
            band = BANDS[3]
        else:
            band = BANDS[4]

        bands[band] += 1
        total_scored += 1

        tier = risk_tier or "unknown"
        tier_counts = by_tier.setdefault(tier, {name: 0 for name in BANDS})
        tier_counts[band] += 1

    return {
        "total_scored": total_scored,
        "bands": [{"band": band, "count": bands[band]} for band in BANDS],
        "by_tier": by_tier,
        "unscored": unscored,
    }


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _MemorySession:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, _statement):
            return _Result(self._rows)

    that_app = FastAPI()

    @that_app.get("/api/servers/confidence-bands")
    def confidence_bands(db: Session = Depends(get_session)):
        return confidence_band_histogram(db)

    rows = [
        ("server-1", "malicious", "high", 0.1, None),
        ("server-2", "suspicious", "medium", 0.35, None),
        ("server-3", "clean", "low", 0.55, None),
        ("server-4", "clean", "low", 0.9, None),
        ("server-5", None, None, None, None),
    ]
    that_app.dependency_overrides[get_session] = lambda: _MemorySession(rows)

    with TestClient(that_app) as client:
        response = client.get("/api/servers/confidence-bands")
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["count"] for item in payload["bands"]) == 4
        assert payload["unscored"] == 1

    print("PASS")