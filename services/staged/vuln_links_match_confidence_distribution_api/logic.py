"""Data and computation layer for the vuln link confidence distribution service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


BUCKETS = ("<0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", ">=0.8")


def db_session(db: Session = Depends(get_session)) -> Session:
    """FastAPI dependency exposing the real application database session."""
    return db


def _bucket_for_confidence(confidence: float) -> str:
    if confidence < 0.2:
        return "<0.2"
    if confidence < 0.4:
        return "0.2-0.4"
    if confidence < 0.6:
        return "0.4-0.6"
    if confidence < 0.8:
        return "0.6-0.8"
    return ">=0.8"


def _distribution_rows(
    db: Session,
    days: int = 90,
    min_confidence: float = 0.0,
    server_id: Optional[str] = None,
) -> Iterable[Any]:
    days = max(1, min(365, int(days)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    query = (
        select(
            VulnLink.match_confidence,
            VulnLink.match_basis,
            VulnAdvisory.severity,
        )
        .join(VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id)
        .where(VulnLink.linked_at >= cutoff)
        .where(VulnLink.match_confidence >= min_confidence)
    )
    if server_id:
        query = query.where(VulnLink.server_id == server_id)

    return db.execute(query).all()


def match_confidence_distribution(
    db: Session,
    days: int = 90,
    min_confidence: float = 0.0,
    server_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return the confidence distribution and supporting aggregate counts."""
    rows = list(_distribution_rows(db, days, min_confidence, server_id))

    counts = {bucket: 0 for bucket in BUCKETS}
    basis_counts: Dict[str, int] = {}
    basis_totals: Dict[str, float] = {}
    severity_counts: Dict[str, int] = {}

    for confidence, match_basis, severity in rows:
        confidence = float(confidence)
        bucket = _bucket_for_confidence(confidence)
        counts[bucket] += 1

        basis = match_basis or "unknown"
        basis_counts[basis] = basis_counts.get(basis, 0) + 1
        basis_totals[basis] = basis_totals.get(basis, 0.0) + confidence

        severity_key = severity or "unknown"
        severity_counts[severity_key] = severity_counts.get(severity_key, 0) + 1

    by_basis = [
        {
            "match_basis": basis,
            "count": basis_counts[basis],
            "avg_confidence": basis_totals[basis] / basis_counts[basis],
        }
        for basis in sorted(basis_counts)
    ]
    by_severity = [
        {"severity": severity, "count": severity_counts[severity]}
        for severity in sorted(severity_counts)
    ]

    return {
        "days": max(1, min(365, int(days))),
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]}
            for bucket in BUCKETS
        ],
        "total": len(rows),
        "by_basis": by_basis,
        "by_severity": by_severity,
    }


def get_match_confidence_distribution(
    db: Session,
    days: int = 90,
    min_confidence: float = 0.0,
    server_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for callers using the service getter naming convention."""
    return match_confidence_distribution(db, days, min_confidence, server_id)


def _self_test() -> None:
    values = [0.1, 0.35, 0.55, 0.9]
    buckets = [_bucket_for_confidence(value) for value in values]
    assert buckets == ["<0.2", "0.2-0.4", "0.4-0.6", ">=0.8"]
    print("PASS")


if __name__ == "__main__":
    _self_test()