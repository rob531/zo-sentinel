"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BAND_LABELS = (
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
    "null",
)


def build_confidence_profile(db: Session) -> Dict[str, Any]:
    """Build the confidence profile for the real registry table."""
    verdict_rows = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count().label("count"),
            func.avg(McpServerRegistry.confidence).label("avg_confidence"),
            func.min(McpServerRegistry.confidence).label("min_confidence"),
            func.max(McpServerRegistry.confidence).label("max_confidence"),
            func.sum(
                case(
                    (McpServerRegistry.confidence.is_(None), 1),
                    else_=0,
                )
            ).label("null_confidence"),
        )
        .group_by(McpServerRegistry.verdict)
        .order_by(McpServerRegistry.verdict)
    ).all()

    by_verdict: List[Dict[str, Any]] = []
    for verdict, count, avg_confidence, min_confidence, max_confidence, null_confidence in verdict_rows:
        by_verdict.append(
            {
                "verdict": verdict,
                "count": int(count or 0),
                "avg_confidence": (
                    float(avg_confidence) if avg_confidence is not None else None
                ),
                "min_confidence": (
                    float(min_confidence) if min_confidence is not None else None
                ),
                "max_confidence": (
                    float(max_confidence) if max_confidence is not None else None
                ),
                "null_confidence": int(null_confidence or 0),
            }
        )

    band_expression = case(
        (McpServerRegistry.confidence.is_(None), "null"),
        (McpServerRegistry.confidence < 0.2, "0.0-0.2"),
        (McpServerRegistry.confidence < 0.4, "0.2-0.4"),
        (McpServerRegistry.confidence < 0.6, "0.4-0.6"),
        (McpServerRegistry.confidence < 0.8, "0.6-0.8"),
        (McpServerRegistry.confidence <= 1.0, "0.8-1.0"),
        else_="out_of_range",
    )
    band_rows = db.execute(
        select(band_expression, func.count())
        .group_by(band_expression)
    ).all()

    band_counts = {band: 0 for band in _BAND_LABELS}
    for band, count in band_rows:
        band_counts[band] = int(count or 0)

    bands = [
        {"band": band, "count": band_counts[band]}
        for band in _BAND_LABELS
    ]
    if "out_of_range" in band_counts:
        bands.append({"band": "out_of_range", "count": band_counts["out_of_range"]})

    low_confidence_rows = db.execute(
        select(McpServerRegistry.registry_source, func.count())
        .where(
            or_(
                McpServerRegistry.confidence.is_(None),
                McpServerRegistry.confidence < 0.5,
            )
        )
        .group_by(McpServerRegistry.registry_source)
        .order_by(McpServerRegistry.registry_source)
    ).all()

    low_confidence_by_source = [
        {
            "registry_source": source or "unknown",
            "count": int(count or 0),
        }
        for source, count in low_confidence_rows
    ]

    total_rows = sum(item["count"] for item in by_verdict)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_rows": total_rows,
        "by_verdict": by_verdict,
        "bands": bands,
        "low_confidence_by_source": low_confidence_by_source,
    }


# Compatibility names for the service router and direct contract exercises.
get_confidence_profile = build_confidence_profile
confidence_profile = build_confidence_profile
registry_confidence_profile = build_confidence_profile
build_profile = build_confidence_profile


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="trusted-1",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.9,
                    registry_source="seed",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="trusted-2",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.8,
                    registry_source="seed",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="high-risk",
                    verdict="HIGH_RISK",
                    confidence=0.2,
                    registry_source="seed",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="null-confidence",
                    verdict="HIGH_RISK",
                    confidence=None,
                    registry_source="seed",
                    risk_tier="HIGH",
                ),
            ]
        )
        db.commit()

        local_app = FastAPI()

        @local_app.get("/profile")
        def profile(db: Session = Depends(get_session)):
            return build_confidence_profile(db)

        local_app.dependency_overrides[get_session] = lambda: db
        result = profile(db)

        assert result["total_rows"] == 4
        assert len({item["verdict"] for item in result["by_verdict"]}) == 2
        assert sum(item["count"] for item in result["bands"]) == 4
        assert sum(
            item["null_confidence"] for item in result["by_verdict"]
        ) == 1

    print("PASS")