"""Logic for the vuln-advisory top-packages service."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


_MAX_LIMIT = 100
_DEFAULT_LIMIT = 25
_SEVERITY_BY_RANK = {
    4: "critical",
    3: "high",
    2: "medium",
    1: "low",
    0: "unknown",
}


def top_packages(db: Session, limit: int = _DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Return the most frequent advisory packages and ecosystems."""
    try:
        bounded_limit = int(limit)
    except (TypeError, ValueError):
        bounded_limit = _DEFAULT_LIMIT
    bounded_limit = max(1, min(bounded_limit, _MAX_LIMIT))

    ecosystem = func.coalesce(VulnAdvisory.ecosystem, "unknown").label("ecosystem")
    package = func.coalesce(VulnAdvisory.package, "unknown").label("package")
    severity_rank = case(
        (VulnAdvisory.severity == "critical", 4),
        (VulnAdvisory.severity == "high", 3),
        (VulnAdvisory.severity == "medium", 2),
        (VulnAdvisory.severity == "low", 1),
        else_=0,
    )

    rows = db.execute(
        select(
            ecosystem,
            package,
            func.count(VulnAdvisory.id).label("count"),
            func.max(severity_rank).label("max_severity_rank"),
            func.max(VulnAdvisory.published_at).label("latest_published_at"),
        )
        .group_by(ecosystem, package)
        .order_by(func.count(VulnAdvisory.id).desc(), package.asc())
        .limit(bounded_limit)
    ).all()

    result: List[Dict[str, Any]] = []
    for ecosystem_value, package_value, count, max_rank, latest_published_at in rows:
        rank = int(max_rank or 0)
        result.append(
            {
                "ecosystem": ecosystem_value or "unknown",
                "package": package_value or "unknown",
                "count": int(count or 0),
                "max_severity": _SEVERITY_BY_RANK.get(rank, "unknown"),
                "max_severity_rank": rank,
                "latest_published_at": latest_published_at,
            }
        )
    return result


get_top_packages = top_packages