"""Logic for the vulnerability link match-basis aggregation service."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


def _bounded_limit(limit: int) -> int:
    """Return a valid positive limit no greater than the service maximum."""
    return max(1, min(int(limit), 50))


def get_match_basis_breakdown(
    db: Session, limit: int = 10
) -> list[dict[str, object]]:
    """Aggregate vulnerability links by the basis used to match them."""
    bounded_limit = _bounded_limit(limit)

    statement = (
        select(
            VulnLink.match_basis.label("match_basis"),
            func.count(VulnLink.id).label("link_count"),
            func.count(func.distinct(VulnLink.server_id)).label("server_count"),
            func.count(func.distinct(VulnLink.advisory_id)).label("advisory_count"),
            func.avg(VulnLink.match_confidence).label("avg_match_confidence"),
        )
        .select_from(VulnLink)
        .join(VulnAdvisory, VulnLink.advisory_id == VulnAdvisory.id)
        .group_by(VulnLink.match_basis)
        .order_by(
            func.count(VulnLink.id).desc(),
            VulnLink.match_basis.asc(),
        )
        .limit(bounded_limit)
    )

    rows = db.execute(statement).all()
    return [
        {
            "match_basis": row.match_basis,
            "link_count": int(row.link_count),
            "server_count": int(row.server_count),
            "advisory_count": int(row.advisory_count),
            "avg_match_confidence": float(row.avg_match_confidence or 0.0),
        }
        for row in rows
    ]


match_basis_breakdown = get_match_basis_breakdown


if __name__ == "__main__":
    assert _bounded_limit(10) == 10
    assert _bounded_limit(50) == 50
    assert _bounded_limit(51) == 50
    assert _bounded_limit(0) == 1
    print("PASS")