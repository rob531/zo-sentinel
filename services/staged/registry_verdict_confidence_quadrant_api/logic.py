"""logic.py -- the service's data/computation layer (one concern, one file).

The registry is read through the real application SQLAlchemy session and
model. This module does not define alternate models, engines, or persistence
layers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_VERDICT_GROUPS = (
    "trusted",
    "controlled",
    "caution",
    "severe",
    "unknown",
)
_CONFIDENCE_BANDS = ("high", "medium", "low")
_TRUSTED_VERDICTS = {"TRUSTED_GENERAL", "TRUSTED_RESEARCH"}
_CONTROLLED_VERDICTS = {"ENTERPRISE_CONTROLLED"}
_CAUTION_VERDICTS = {"CAUTION_LIMITED"}
_SEVERE_VERDICTS = {"HIGH_RISK_ISOLATED", "KNOWN_THREAT"}


def _verdict_group(value: Any) -> str:
    """Map a registry verdict to its public quadrant group."""
    if value is None:
        return "unknown"
    verdict = str(value).strip().upper()
    if not verdict:
        return "unknown"
    if verdict in _TRUSTED_VERDICTS:
        return "trusted"
    if verdict in _CONTROLLED_VERDICTS:
        return "controlled"
    if verdict in _CAUTION_VERDICTS:
        return "caution"
    if verdict in _SEVERE_VERDICTS:
        return "severe"
    if verdict == "INSUFFICIENT":
        return "unknown"
    return "unknown"


def _confidence_band(value: Any) -> Optional[str]:
    """Return the confidence band, or None when confidence is missing."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(confidence):
        return None
    if confidence >= 0.70:
        return "high"
    if confidence >= 0.40:
        return "medium"
    return "low"


def _is_stale(value: Any, now: datetime) -> bool:
    """Whether an assessment is strictly older than thirty days."""
    if value is None:
        return False
    if isinstance(value, datetime):
        assessed = value
        if assessed.tzinfo is None:
            assessed = assessed.replace(tzinfo=timezone.utc)
        else:
            assessed = assessed.astimezone(timezone.utc)
        return assessed < now - timedelta(days=30)
    if isinstance(value, date):
        return value < (now - timedelta(days=30)).date()
    return False


def _aggregate_rows(
    rows: Iterable[Tuple[Any, ...]],
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Aggregate selected registry rows into the API payload."""
    current_time = now or datetime.now(timezone.utc)
    counts: Dict[Tuple[str, str], int] = {}
    missing_confidence_count = 0
    stale_assessment_count = 0
    total_servers = 0

    for row in rows:
        (
            server_id,
            verdict,
            confidence,
            risk_tier,
            registry_source,
            last_assessed,
        ) = row
        total_servers += 1
        group = _verdict_group(verdict)
        band = _confidence_band(confidence)
        if band is None:
            missing_confidence_count += 1
        else:
            key = (group, band)
            counts[key] = counts.get(key, 0) + 1
        if _is_stale(last_assessed, current_time):
            stale_assessment_count += 1

    cells: List[Dict[str, Any]] = []
    for group in _VERDICT_GROUPS:
        for band in _CONFIDENCE_BANDS:
            count = counts.get((group, band), 0)
            if count:
                cells.append(
                    {
                        "verdict_group": group,
                        "confidence_band": band,
                        "count": count,
                    }
                )

    return {
        "total_servers": total_servers,
        "cells": cells,
        "missing_confidence_count": missing_confidence_count,
        "stale_assessment_count": stale_assessment_count,
        "generated_at": current_time,
    }


def get_verdict_confidence_quadrant(
    db: Session,
    server_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the verdict/certainty quadrant for registered MCP servers."""
    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.verdict,
        McpServerRegistry.confidence,
        McpServerRegistry.risk_tier,
        McpServerRegistry.registry_source,
        McpServerRegistry.last_assessed,
    )
    if server_id is not None:
        statement = statement.where(McpServerRegistry.server_id == server_id)

    rows = db.execute(statement).all()
    return _aggregate_rows(rows)


# Keep the data-layer entry points discoverable for thin routers and tests.
build_verdict_confidence_quadrant = get_verdict_confidence_quadrant
get_verdict_confidence_quadrant_data = get_verdict_confidence_quadrant


if __name__ == "__main__":
    # The in-memory database exists only for this self-test. Production code
    # always receives the real app.db session through get_session.
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(
                    server_id="trusted-high",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.91,
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="trusted-low",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.22,
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="severe-high",
                    verdict="HIGH_RISK_ISOLATED",
                    confidence=0.88,
                    registry_source="test",
                ),
                McpServerRegistry(
                    server_id="missing-confidence",
                    verdict="INSUFFICIENT",
                    confidence=None,
                    registry_source="test",
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()

        def override_get_session():
            yield test_db

        test_app.dependency_overrides[get_session] = override_get_session
        payload = get_verdict_confidence_quadrant(test_db)
        cells = {
            (cell["verdict_group"], cell["confidence_band"]): cell["count"]
            for cell in payload["cells"]
        }
        assert payload["total_servers"] == 4
        assert cells[("trusted", "high")] == 1
        assert cells[("trusted", "low")] == 1
        assert payload["missing_confidence_count"] == 1

    print("PASS")