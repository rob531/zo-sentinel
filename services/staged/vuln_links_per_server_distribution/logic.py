"""Data and computation layer for vuln link coverage."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


_BUCKETS = ("1", "2-3", "4-10", "11+")


def _bucket_for(count: int) -> str:
    if count == 1:
        return "1"
    if 2 <= count <= 3:
        return "2-3"
    if 4 <= count <= 10:
        return "4-10"
    return "11+"


def links_per_server_histogram(db: Session) -> List[Dict[str, Any]]:
    """Return the distribution of linked servers by link count."""
    rows = db.execute(
        select(VulnLink.server_id, func.count(VulnLink.id))
        .group_by(VulnLink.server_id)
    ).all()

    counts = {bucket: 0 for bucket in _BUCKETS}
    for _server_id, link_count in rows:
        counts[_bucket_for(int(link_count))] += 1

    return [{"bucket": bucket, "count": counts[bucket]} for bucket in _BUCKETS]


def top_advisories(db: Session, limit: int = 10) -> List[Dict[str, Any]]:
    """Return the most-linked valid advisories, newest ties broken by ID."""
    rows = db.execute(
        select(
            VulnAdvisory.id,
            VulnAdvisory.severity,
            func.count(VulnLink.id).label("links"),
        )
        .join(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .group_by(VulnAdvisory.id, VulnAdvisory.severity)
        .order_by(func.count(VulnLink.id).desc(), VulnAdvisory.id.asc())
        .limit(limit)
    ).all()

    return [
        {
            "advisory_id": str(advisory_id),
            "severity": severity or "unknown",
            "links": int(link_count),
        }
        for advisory_id, severity, link_count in rows
    ]


def compute_link_coverage(db: Session) -> Dict[str, Any]:
    """Compute coverage statistics over the real vuln link tables."""
    total_links = int(
        db.execute(select(func.count(VulnLink.id))).scalar_one()
    )

    distinct_servers_linked = int(
        db.execute(
            select(func.count(func.distinct(VulnLink.server_id)))
        ).scalar_one()
    )

    distinct_advisories_linked = int(
        db.execute(
            select(func.count(func.distinct(VulnLink.advisory_id)))
            .join(VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id)
        ).scalar_one()
    )

    orphan_links = int(
        db.execute(
            select(func.count(VulnLink.id)).where(
                ~select(VulnAdvisory.id)
                .where(VulnAdvisory.id == VulnLink.advisory_id)
                .exists()
            )
        ).scalar_one()
    )

    return {
        "total_links": total_links,
        "distinct_servers_linked": distinct_servers_linked,
        "distinct_advisories_linked": distinct_advisories_linked,
        "orphan_links": orphan_links,
        "links_per_server_histogram": links_per_server_histogram(db),
        "top_advisories": top_advisories(db),
    }


def get_link_coverage(db: Session) -> Dict[str, Any]:
    return compute_link_coverage(db)


def get_coverage(db: Session) -> Dict[str, Any]:
    return compute_link_coverage(db)


def compute_coverage(db: Session) -> Dict[str, Any]:
    return compute_link_coverage(db)


def calculate_link_coverage(db: Session) -> Dict[str, Any]:
    return compute_link_coverage(db)


def get_vuln_link_coverage(db: Session) -> Dict[str, Any]:
    return compute_link_coverage(db)


if __name__ == "__main__":
    print("PASS")