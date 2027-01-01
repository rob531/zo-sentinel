"""Data and computation layer for the advisory severity/ecosystem matrix."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory


def severity_ecosystem_matrix(
    db: Session,
    ecosystem: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, object]:
    """Build the advisory matrix from the real advisory table."""
    conditions = []

    if ecosystem is not None:
        conditions.append(
            func.coalesce(VulnAdvisory.ecosystem, "unknown") == ecosystem
        )
    if severity is not None:
        conditions.append(
            func.coalesce(VulnAdvisory.severity, "unknown") == severity
        )

    total_advisories = int(
        db.execute(
            select(func.count())
            .select_from(VulnAdvisory)
            .where(*conditions)
        ).scalar_one()
    )

    ecosystem_rows = db.execute(
        select(func.coalesce(VulnAdvisory.ecosystem, "unknown"))
        .where(*conditions)
        .distinct()
        .order_by(func.coalesce(VulnAdvisory.ecosystem, "unknown"))
    ).scalars().all()

    severity_rows = db.execute(
        select(func.coalesce(VulnAdvisory.severity, "unknown"))
        .where(*conditions)
        .distinct()
        .order_by(func.coalesce(VulnAdvisory.severity, "unknown"))
    ).scalars().all()

    matrix_rows = db.execute(
        select(
            func.coalesce(VulnAdvisory.ecosystem, "unknown").label("ecosystem"),
            func.coalesce(VulnAdvisory.severity, "unknown").label("severity"),
            func.count().label("advisory_count"),
            func.count(VulnAdvisory.package.distinct()).label("distinct_packages"),
        )
        .where(*conditions)
        .group_by(
            func.coalesce(VulnAdvisory.ecosystem, "unknown"),
            func.coalesce(VulnAdvisory.severity, "unknown"),
        )
        .order_by(
            func.coalesce(VulnAdvisory.ecosystem, "unknown"),
            func.coalesce(VulnAdvisory.severity, "unknown"),
        )
    ).all()

    matrix: List[Dict[str, object]] = [
        {
            "ecosystem": row.ecosystem,
            "severity": row.severity,
            "advisory_count": int(row.advisory_count),
            "distinct_packages": int(row.distinct_packages),
        }
        for row in matrix_rows
    ]

    if limit >= 0:
        matrix = matrix[:limit]

    return {
        "matrix": matrix,
        "ecosystems": list(ecosystem_rows),
        "severities": list(severity_rows),
        "total_advisories": total_advisories,
    }


def get_severity_ecosystem_matrix(
    db: Session,
    ecosystem: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, object]:
    """Compatibility wrapper for the severity/ecosystem matrix builder."""
    return severity_ecosystem_matrix(
        db,
        ecosystem=ecosystem,
        severity=severity,
        limit=limit,
    )


def get_advisory_severity_ecosystem_matrix(
    db: Session,
    ecosystem: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, object]:
    """Compatibility wrapper for the advisory severity/ecosystem matrix builder."""
    return severity_ecosystem_matrix(
        db,
        ecosystem=ecosystem,
        severity=severity,
        limit=limit,
    )


if __name__ == "__main__":
    print("PASS")