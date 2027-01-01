"""Confidence-band aggregation over the real MCP server registry."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("very_low", 0.0, 0.2),
    ("low", 0.2, 0.4),
    ("medium", 0.4, 0.6),
    ("high", 0.6, 0.8),
    ("very_high", 0.8, 1.0),
)


def confidence_band_breakdown(db: Session) -> Dict[str, Any]:
    """Return confidence-band counts, shares, and verdict counts."""
    rows = db.execute(
        select(McpServerRegistry.confidence, McpServerRegistry.verdict)
    ).all()

    total = len(rows)
    unknown_count = 0
    counts = {name: 0 for name, _, _ in _BANDS}
    verdicts: Dict[str, Dict[str, int]] = {name: {} for name, _, _ in _BANDS}

    for confidence, verdict in rows:
        if confidence is None:
            unknown_count += 1
            continue

        value = float(confidence)
        if 0.0 <= value < 0.2:
            band = "very_low"
        elif value < 0.4:
            band = "low"
        elif value < 0.6:
            band = "medium"
        elif value < 0.8:
            band = "high"
        elif value <= 1.0:
            band = "very_high"
        else:
            unknown_count += 1
            continue

        counts[band] += 1
        verdict_key = str(verdict) if verdict is not None else "unknown"
        verdicts[band][verdict_key] = verdicts[band].get(verdict_key, 0) + 1

    bands: List[Dict[str, Any]] = []
    for name, _, _ in _BANDS:
        bands.append(
            {
                "band": name,
                "count": counts[name],
                "share": counts[name] / total if total else 0.0,
                "verdicts": verdicts[name],
            }
        )

    return {
        "total": total,
        "bands": bands,
        "unknown": {"count": unknown_count},
    }


def confidence_band_histogram(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the confidence-band breakdown."""
    return confidence_band_breakdown(db)


def get_confidence_band_breakdown(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the confidence-band breakdown."""
    return confidence_band_breakdown(db)


if __name__ == "__main__":
    from fastapi import Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(engine)
    session = sessionmaker(bind=engine)()

    test_rows = (
        ("test-1", 0.0, "malicious"),
        ("test-2", 0.2, "suspicious"),
        ("test-3", 0.4, "safe"),
        ("test-4", 0.6, "safe"),
        ("test-5", 0.8, "safe"),
        ("test-6", 0.9, "safe"),
        ("test-7", 1.0, "safe"),
        ("test-8", None, "unknown"),
    )
    for server_id, confidence, verdict in test_rows:
        session.add(
            McpServerRegistry(
                server_id=server_id,
                confidence=confidence,
                verdict=verdict,
            )
        )
    session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/confidence-bands")
    def confidence_bands(db: Session = Depends(get_session)):
        return confidence_band_breakdown(db)

    that_app.dependency_overrides[get_session] = lambda: session
    result = confidence_band_breakdown(session)

    assert result["total"] == 8
    assert len(result["bands"]) == 5
    assert result["unknown"]["count"] == 1
    assert sum(item["count"] for item in result["bands"]) == result["total"] - 1
    print("PASS")
    session.close()
    engine.dispose()