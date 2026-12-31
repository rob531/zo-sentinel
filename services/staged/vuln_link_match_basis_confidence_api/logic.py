"""Data and computation layer for vulnerability-link match-basis profiling."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import VulnLink


def match_basis_profile(db: Session) -> Dict[str, Any]:
    """Aggregate vulnerability links by their match basis."""
    rows = db.execute(
        select(
            VulnLink.match_basis,
            func.count(VulnLink.id).label("links"),
            func.count(func.distinct(VulnLink.server_id)).label("servers"),
            func.count(func.distinct(VulnLink.advisory_id)).label("advisories"),
            func.avg(VulnLink.match_confidence).label("avg_confidence"),
            func.min(VulnLink.match_confidence).label("min_confidence"),
            func.max(VulnLink.match_confidence).label("max_confidence"),
            func.sum(
                case((VulnLink.match_confidence < 0.5, 1), else_=0)
            ).label("low_confidence_links"),
        )
        .group_by(VulnLink.match_basis)
        .order_by(VulnLink.match_basis)
    ).all()

    basis: list[dict[str, Any]] = []
    total_links = 0

    for (
        match_basis,
        links,
        servers,
        advisories,
        avg_confidence,
        min_confidence,
        max_confidence,
        low_confidence_links,
    ) in rows:
        link_count = int(links or 0)
        total_links += link_count
        low_count = int(low_confidence_links or 0)

        basis.append(
            {
                "match_basis": match_basis,
                "links": link_count,
                "servers": int(servers or 0),
                "advisories": int(advisories or 0),
                "avg_confidence": float(avg_confidence or 0.0),
                "min_confidence": float(min_confidence or 0.0),
                "max_confidence": float(max_confidence or 0.0),
                "low_confidence_share": low_count / link_count if link_count else 0.0,
            }
        )

    return {"basis": basis, "total_links": total_links}