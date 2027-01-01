"""logic.py -- data/computation layer for vuln_advisory_package_depth_api.

Provides a single pure function that aggregates vulnerability advisory data
per ecosystem. Mirrors the exemplar style: imports the real data layer
(app.db, app.models) and uses SQLAlchemy Core/ORM constructs.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def advisory_package_depth(db: Session) -> Dict[str, object]:
    """
    Compute advisory depth statistics.

    Returns a mapping with:
        total: total number of advisories (int)
        ecosystems: list of per‑ecosystem dicts sorted by advisory count
            {
                ecosystem: str,
                advisories: int,
                distinct_packages: int,
                feeds: int,
                alias_coverage: float,          # proportion with non‑null aliases
                advisories_per_package: float,  # mean advisories per distinct package
            }
    """
    # Core aggregation per ecosystem
    rows = db.execute(
        select(
            VulnAdvisory.ecosystem,
            func.count().label("advisories"),
            func.count(func.distinct(VulnAdvisory.package)).label("distinct_packages"),
            func.count(func.distinct(VulnAdvisory.feed)).label("feeds"),
            (
                func.sum(
                    case(
                        (VulnAdvisory.aliases != None, 1),  # non‑null aliases
                        else_=0,
                    )
                )
                / func.count()
            ).label("alias_coverage"),
        )
        .group_by(VulnAdvisory.ecosystem)
    ).all()

    ecosystems: List[Dict[str, object]] = []
    total_advisories = 0

    for (
        ecosystem,
        advisories,
        distinct_packages,
        feeds,
        alias_coverage,
    ) in rows:
        total_advisories += advisories
        # Guard against division by zero – distinct_packages is never zero when advisories > 0
        adv_per_pkg = (
            float(advisories) / distinct_packages
            if distinct_packages
            else 0.0
        )
        ecosystems.append(
            {
                "ecosystem": ecosystem,
                "advisories": advisories,
                "distinct_packages": distinct_packages,
                "feeds": feeds,
                "alias_coverage": float(alias_coverage) if alias_coverage is not None else 0.0,
                "advisories_per_package": adv_per_pkg,
            }
        )

    # Sort descending by advisory count
    ecosystems.sort(key=lambda d: d["advisories"], reverse=True)

    return {"total": total_advisories, "ecosystems": ecosystems}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    # In‑memory SQLite for the self‑test
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine)

    # Create tables
    Base.metadata.create_all(engine)

    # Helper to produce a minimal advisory record
    def make_advisory(
        *,
        id_: int,
        feed: str,
        ecosystem: str,
        package: str,
        aliases: list | None,
    ) -> VulnAdvisory:
        return VulnAdvisory(
            id=id_,
            feed=feed,
            severity="high",
            ecosystem=ecosystem,
            package=package,
            affected_ranges="[]",
            aliases=aliases,
            published_at=datetime.utcnow(),
            fetched_at=datetime.utcnow(),
            identities="[]",
            content_hash="hash",
            source_url="https://example.com",
            summary="test",
        )

    # Seed 8 rows across two ecosystems and two feeds
    seed = [
        make_advisory(id_=1, feed="feedA", ecosystem="npm", package="pkg1", aliases=["CVE-1"]),
        make_advisory(id_=2, feed="feedA", ecosystem="npm", package="pkg2", aliases=None),
        make_advisory(id_=3, feed="feedB", ecosystem="npm", package="pkg1", aliases=["CVE-2"]),
        make_advisory(id_=4, feed="feedB", ecosystem="npm", package="pkg3", aliases=None),
        make_advisory(id_=5, feed="feedA", ecosystem="npm", package="pkg4", aliases=[]),
        make_advisory(id_=6, feed="feedA", ecosystem="pypi", package="pkg5", aliases=["CVE-3"]),
        make_advisory(id_=7, feed="feedB", ecosystem="pypi", package="pkg6", aliases=None),
        make_advisory(id_=8, feed="feedB", ecosystem="pypi", package="pkg5", aliases=[]),
    ]

    with TestingSession() as db:
        db.add_all(seed)
        db.commit()

        result = advisory_package_depth(db)

    # Assertions matching the contract
    assert result["total"] == 8, "total advisory count mismatch"
    assert len(result["ecosystems"]) == 2, "expected two ecosystems"

    # Determine which ecosystem appears first after sorting (npm has 5 advisories)
    first_ecosystem = result["ecosystems"][0]
    assert first_ecosystem["ecosystem"] == "npm", "first ecosystem should be npm"
    assert first_ecosystem["advisories"] == 5, "npm advisory count mismatch"

    # Alias coverage must be a float between 0 and 1
    ac = first_ecosystem["alias_coverage"]
    assert isinstance(ac, float) and 0.0 <= ac <= 1.0, "alias coverage out of bounds"

    print("PASS")