"""logic.py -- data/computation for the vuln_link_confidence_matrix service.

Provides a single pure function that queries the real application models
(VulnLink joined to VulnAdvisory) and returns a confidence‑matrix summary.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


def _band_name(confidence: float) -> str:
    """Return the confidence band name for a given confidence value."""
    if confidence >= 0.8:
        return "high"
    if confidence >= 0.5:
        return "medium"
    return "low"


def confidence_matrix(
    db: Session,
    ecosystem: Optional[str] = None,
    severity: Optional[str] = None,
) -> Dict:
    """
    Build a cross‑tab of match_basis vs confidence band.

    Returns a dict matching the contract:
    {
        "ecosystem": str | None,
        "severity": str | None,
        "total_links": int,
        "basis_counts": {match_basis: int, ...},
        "confidence_buckets": {"high": int, "medium": int, "low": int},
        "rows": [
            {
                "match_basis": str,
                "band": "high" | "medium" | "low",
                "server_count": int,
                "link_count": int,
            },
            ...
        ],
    }
    """
    # Base query with required join
    stmt = (
        select(
            VulnLink.match_basis,
            VulnLink.match_confidence,
            VulnLink.server_id,
        )
        .join(VulnAdvisory, VulnLink.advisory_id == VulnAdvisory.id)
    )

    # Apply optional filters
    if ecosystem is not None:
        stmt = stmt.where(VulnAdvisory.ecosystem == ecosystem)
    if severity is not None:
        stmt = stmt.where(VulnAdvisory.severity == severity)

    rows = db.execute(stmt).all()

    total_links = 0
    basis_counts: Dict[str, int] = defaultdict(int)
    confidence_buckets: Dict[str, int] = {"high": 0, "medium": 0, "low": 0}
    cell_data: Dict[
        tuple[str, str],
        dict[str, object],
    ] = {}

    for match_basis, match_confidence, server_id in rows:
        total_links += 1
        band = _band_name(match_confidence)

        # aggregate per basis
        basis_counts[match_basis] += 1

        # aggregate per confidence bucket
        confidence_buckets[band] += 1

        # aggregate per (basis, band) cell
        key = (match_basis, band)
        cell = cell_data.setdefault(
            key,
            {"link_count": 0, "servers": set()},
        )
        cell["link_count"] += 1
        cell["servers"].add(server_id)

    # Build rows list for output
    out_rows: List[dict] = []
    for (basis, band), cell in cell_data.items():
        out_rows.append(
            {
                "match_basis": basis,
                "band": band,
                "server_count": len(cell["servers"]),
                "link_count": cell["link_count"],
            }
        )

    # Ensure all three bands are present even if zero
    for band in ("high", "medium", "low"):
        confidence_buckets.setdefault(band, 0)

    return {
        "ecosystem": ecosystem,
        "severity": severity,
        "total_links": total_links,
        "basis_counts": dict(basis_counts),
        "confidence_buckets": confidence_buckets,
        "rows": out_rows,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite for the self‑test
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables for the models we use
    from app.models import Base  # type: ignore  # noqa: E402

    Base.metadata.create_all(bind=engine)

    # Override the dependency used by the service
    def get_test_session() -> Session:
        return SessionLocal()

    # Seed test data
    with SessionLocal() as db:
        advisory = VulnAdvisory(
            id=1,
            feed="test-feed",
            source_url="http://example.com/advisory",
            ecosystem="npm",
            severity="high",
            package="testpkg",
            published_at=func.now(),
        )
        db.add(advisory)
        db.flush()  # obtain advisory.id if needed

        links = [
            VulnLink(
                id=1,
                advisory_id=advisory.id,
                server_id=101,
                match_basis="package",
                match_value="testpkg",
                match_confidence=0.9,
            ),
            VulnLink(
                id=2,
                advisory_id=advisory.id,
                server_id=102,
                match_basis="package",
                match_value="testpkg",
                match_confidence=0.6,
            ),
            VulnLink(
                id=3,
                advisory_id=advisory.id,
                server_id=103,
                match_basis="package",
                match_value="testpkg",
                match_confidence=0.3,
            ),
        ]
        db.add_all(links)
        db.commit()

        # Run the function under test
        result = confidence_matrix(db)

    # Assertions per acceptance criteria
    assert result["total_links"] == 3, "total_links mismatch"
    assert result["confidence_buckets"]["high"] == 1, "high bucket count mismatch"
    for band in ("high", "medium", "low"):
        assert band in result["confidence_buckets"], f"{band} key missing"

    print("PASS")
    sys.exit(0)