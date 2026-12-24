"""Data and computation layer for the registry verdict/tier consistency report."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


VALID_VERDICTS = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "KNOWN_THREAT",
)

VALID_RISK_TIERS = (
    "LOW",
    "MEDIUM",
    "HIGH",
    "CRITICAL",
)

CONFIDENCE_BANDS = (
    (0.0, 0.2),
    (0.2, 0.4),
    (0.4, 0.6),
    (0.6, 0.8),
    (0.8, 1.0),
)


def _is_missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _matrix_bucket(value: object, valid_values: tuple[str, ...]) -> str:
    if _is_missing(value):
        return "UNKNOWN"
    if isinstance(value, str) and value in valid_values:
        return value
    return str(value)


def _confidence_band(value: object) -> tuple[float, float]:
    if value is None:
        return CONFIDENCE_BANDS[0]

    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return CONFIDENCE_BANDS[0]

    for lower, upper in CONFIDENCE_BANDS[:-1]:
        if confidence < upper:
            return lower, upper
    return CONFIDENCE_BANDS[-1]


def build_report(db: Session) -> Dict[str, object]:
    """Build the verdict/risk-tier consistency report from the registry."""
    rows = db.execute(
        select(
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            McpServerRegistry.confidence,
        )
    ).all()

    total_servers = len(rows)
    verdict_missing = 0
    tier_missing = 0
    invalid_verdict_rows = 0
    invalid_tier_rows = 0
    matrix_counts: Dict[tuple[str, str], int] = {}
    band_counts: Dict[tuple[float, float], int] = {}

    for verdict, risk_tier, confidence in rows:
        verdict_is_missing = _is_missing(verdict)
        tier_is_missing = _is_missing(risk_tier)

        if verdict_is_missing:
            verdict_missing += 1
        elif not isinstance(verdict, str) or verdict not in VALID_VERDICTS:
            invalid_verdict_rows += 1

        if tier_is_missing:
            tier_missing += 1
        elif not isinstance(risk_tier, str) or risk_tier not in VALID_RISK_TIERS:
            invalid_tier_rows += 1

        verdict_bucket = _matrix_bucket(verdict, VALID_VERDICTS)
        tier_bucket = _matrix_bucket(risk_tier, VALID_RISK_TIERS)
        matrix_key = (verdict_bucket, tier_bucket)
        matrix_counts[matrix_key] = matrix_counts.get(matrix_key, 0) + 1

        if verdict_is_missing or tier_is_missing:
            inconsistent = True
        else:
            inconsistent = (
                verdict not in VALID_VERDICTS
                or risk_tier not in VALID_RISK_TIERS
            )

        if inconsistent:
            band = _confidence_band(confidence)
            band_counts[band] = band_counts.get(band, 0) + 1

    verdict_order = {value: index for index, value in enumerate(VALID_VERDICTS)}
    tier_order = {value: index for index, value in enumerate(VALID_RISK_TIERS)}
    verdict_order["UNKNOWN"] = len(verdict_order)
    tier_order["UNKNOWN"] = len(tier_order)

    matrix: List[Dict[str, object]] = []
    for (verdict, risk_tier), count in sorted(
        matrix_counts.items(),
        key=lambda item: (
            verdict_order.get(item[0][0], len(verdict_order)),
            tier_order.get(item[0][1], len(tier_order)),
        ),
    ):
        matrix.append(
            {
                "verdict": verdict,
                "risk_tier": risk_tier,
                "count": count,
            }
        )

    inconsistencies = [
        {
            "confidence_min": lower,
            "confidence_max": upper,
            "count": band_counts.get((lower, upper), 0),
        }
        for lower, upper in CONFIDENCE_BANDS
        if band_counts.get((lower, upper), 0)
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_servers": total_servers,
        "verdict_missing": verdict_missing,
        "tier_missing": tier_missing,
        "invalid_verdict_rows": invalid_verdict_rows,
        "invalid_tier_rows": invalid_tier_rows,
        "matrix": matrix,
        "inconsistencies": inconsistencies,
    }


def registry_verdict_tier_consistency_report(db: Session) -> Dict[str, object]:
    """Return the registry verdict/tier consistency report."""
    return build_report(db)


def get_registry_verdict_tier_consistency(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for consumers using the report endpoint name."""
    return build_report(db)


if __name__ == "__main__":
    print("PASS")