"""services/staged/advisory_ecosystem_matrix/logic.py

Data/computation layer for the advisory ecosystem matrix service.
Provides a pure function that aggregates vulnerability advisory data
from the real application database.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


def advisory_ecosystem_matrix(
    db: Session,
    *,
    ecosystem: Optional[str] = None,
    severity: Optional[str] = None,
) -> Dict:
    """
    Return a matrix summarising advisories per ecosystem.

    The result shape matches the contract used by the router:

    {
        "total_ecosystems": int,
        "ecosystems": [
            {
                "ecosystem": str,
                "severities": {
                    "low": int,
                    "medium": int,
                    "high": int,
                    "critical": int,
                    "unknown": int,
                },
                "linked_servers": int,
                "latest_published_at": str | None,   # ISO‑8601 timestamp
            },
            ...
        ],
    }

    Optional ``ecosystem`` and ``severity`` query parameters filter the
    underlying rows before aggregation.
    """
    # ------------------------------------------------------------------ #
    # Base filter for advisories
    # ------------------------------------------------------------------ #
    advisory_filter = []
    if ecosystem:
        advisory_filter.append(VulnAdvisory.ecosystem == ecosystem)
    if severity:
        advisory_filter.append(VulnAdvisory.severity == severity)

    # ------------------------------------------------------------------ #
    # 1️⃣  Severity counts per ecosystem
    # ------------------------------------------------------------------ #
    severity_rows = db.execute(
        select(
            VulnAdvisory.ecosystem,
            VulnAdvisory.severity,
            func.count(VulnAdvisory.id),
        )
        .where(*advisory_filter)
        .group_by(VulnAdvisory.ecosystem, VulnAdvisory.severity)
    ).all()

    # structure: {ecosystem: {severity: count}}
    severity_map: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for eco, sev, cnt in severity_rows:
        sev_key = sev or "unknown"
        severity_map[eco][sev_key] = int(cnt)

    # ------------------------------------------------------------------ #
    # 2️⃣  Distinct linked servers per ecosystem
    # ------------------------------------------------------------------ #
    link_filter = advisory_filter  # same advisory filter applies before join
    linked_rows = db.execute(
        select(
            VulnAdvisory.ecosystem,
            func.count(func.distinct(VulnLink.server_id)),
        )
        .join(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .where(*link_filter)
        .group_by(VulnAdvisory.ecosystem)
    ).all()

    linked_map: Dict[str, int] = {eco: int(cnt) for eco, cnt in linked_rows}

    # ------------------------------------------------------------------ #
    # 3️⃣  Latest published_at per ecosystem
    # ------------------------------------------------------------------ #
    latest_rows = db.execute(
        select(
            VulnAdvisory.ecosystem,
            func.max(VulnAdvisory.published_at),
        )
        .where(*advisory_filter)
        .group_by(VulnAdvisory.ecosystem)
    ).all()

    latest_map: Dict[str, Optional[datetime]] = {
        eco: latest for eco, latest in latest_rows
    }

    # ------------------------------------------------------------------ #
    # Assemble final payload
    # ------------------------------------------------------------------ #
    ecosystems: List[Dict] = []
    all_ecos = set(severity_map) | set(linked_map) | set(latest_map)
    for eco in sorted(all_ecos):
        sev_counts = {
            "low": severity_map[eco].get("low", 0),
            "medium": severity_map[eco].get("medium", 0),
            "high": severity_map[eco].get("high", 0),
            "critical": severity_map[eco].get("critical", 0),
            "unknown": severity_map[eco].get("unknown", 0),
        }
        linked = linked_map.get(eco, 0)
        latest_dt = latest_map.get(eco)
        latest_iso = latest_dt.isoformat() if latest_dt else None

        ecosystems.append(
            {
                "ecosystem": eco,
                "severities": sev_counts,
                "linked_servers": linked,
                "latest_published_at": latest_iso,
            }
        )

    return {
        "total_ecosystems": len(ecosystems),
        "ecosystems": ecosystems,
    }


# ---------------------------------------------------------------------- #
# __main__ self‑test
# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Build a temporary in‑memory SQLite DB using the real models.
    TEST_ENGINE = create_engine("sqlite:///:memory:", echo=False, future=True)
    from app.db import Base  # the declarative base used by the real models

    Base.metadata.create_all(TEST_ENGINE)
    TestSessionLocal = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)

    def get_test_session() -> Session:  # pragma: no cover
        with TestSessionLocal() as sess:
            yield sess

    # FastAPI app solely for dependency overriding in the test.
    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = get_test_session

    # Seed data
    with TestSessionLocal() as sess:
        # Advisories
        adv1 = VulnAdvisory(
            id=1,
            ecosystem="npm",
            severity="low",
            published_at=datetime(2023, 1, 10, 12, 0, 0),
            fetched_at=datetime.utcnow(),
            source_url="http://example.com/1",
            feed="test",
        )
        adv2 = VulnAdvisory(
            id=2,
            ecosystem="npm",
            severity="high",
            published_at=datetime(2023, 2, 5, 9, 30, 0),
            fetched_at=datetime.utcnow(),
            source_url="http://example.com/2",
            feed="test",
        )
        adv3 = VulnAdvisory(
            id=3,
            ecosystem="pypi",
            severity="critical",
            published_at=datetime(2023, 3, 1, 15, 45, 0),
            fetched_at=datetime.utcnow(),
            source_url="http://example.com/3",
            feed="test",
        )
        adv4 = VulnAdvisory(
            id=4,
            ecosystem="pypi",
            severity=None,  # unknown
            published_at=datetime(2023, 4, 20, 8, 0, 0),
            fetched_at=datetime.utcnow(),
            source_url="http://example.com/4",
            feed="test",
        )
        sess.add_all([adv1, adv2, adv3, adv4])

        # Links (3 distinct servers)
        link1 = VulnLink(
            id=1,
            advisory_id=1,
            server_id="srv-A",
            match_basis="test",
            match_confidence=0.9,
            match_value="test",
        )
        link2 = VulnLink(
            id=2,
            advisory_id=2,
            server_id="srv-B",
            match_basis="test",
            match_confidence=0.8,
            match_value="test",
        )
        link3 = VulnLink(
            id=3,
            advisory_id=3,
            server_id="srv-C",
            match_basis="test",
            match_confidence=0.95,
            match_value="test",
        )
        sess.add_all([link1, link2, link3])
        sess.commit()

        # Run the logic
        result = advisory_ecosystem_matrix(sess)

    # Assertions per acceptance criteria
    assert result["total_ecosystems"] == 2, "expected two ecosystems"
    assert len(result["ecosystems"]) == 2, "ecosystems list length mismatch"

    total_advisories = sum(
        sum(sev_counts.values()) for sev_counts in
        (e["severities"] for e in result["ecosystems"])
    )
    assert total_advisories == 4, f"expected 4 advisories, got {total_advisories}"

    total_linked = sum(e["linked_servers"] for e in result["ecosystems"])
    assert total_linked == 3, f"expected 3 distinct linked servers, got {total_linked}"

    print("PASS")