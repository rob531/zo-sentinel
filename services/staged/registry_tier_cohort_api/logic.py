"""logic.py -- data/computation for the registry_tier_cohort_api service.

Provides a pure function that aggregates the McpServerRegistry table into
cohorts grouped by (registry_source, risk_tier).  The function is used by the
router to build the API response.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Mapping, TypedDict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


class Cohort(TypedDict):
    source: str
    tier: str
    count: int
    min_trust: float | None
    max_trust: float | None
    oldest_assessed: str | None
    newest_assessed: str | None


def get_registry_tier_cohorts(
    db: Session,
    source: str | None = None,
    limit: int = 50,
) -> Mapping[str, object]:
    """Return tier‑cohort aggregation for the registry.

    The result mapping matches the contract expected by the router:

    {
        "generated_at": "<ISO‑8601 UTC timestamp>",
        "cohorts": [Cohort, ...],
        "total_servers": <int>,
    }

    * ``source`` – optional filter on ``registry_source``.
    * ``limit`` – maximum number of cohort entries to return.
    * ``risk_tier`` values that are NULL are reported as ``"UNASSAYED"``.
    """
    # Base query for the aggregation
    stmt = (
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            func.count().label("cnt"),
            func.min(McpServerRegistry.trust_score).label("min_trust"),
            func.max(McpServerRegistry.trust_score).label("max_trust"),
            func.min(McpServerRegistry.last_assessed).label("oldest"),
            func.max(McpServerRegistry.last_assessed).label("newest"),
        )
        .group_by(McpServerRegistry.registry_source, McpServerRegistry.risk_tier)
    )
    if source is not None:
        stmt = stmt.where(McpServerRegistry.registry_source == source)

    rows = db.execute(stmt).all()

    cohorts: List[Cohort] = []
    for (
        reg_source,
        risk_tier,
        cnt,
        min_trust,
        max_trust,
        oldest,
        newest,
    ) in rows:
        tier_str = risk_tier or "UNASSAYED"
        cohorts.append(
            Cohort(
                source=reg_source,
                tier=tier_str,
                count=int(cnt),
                min_trust=float(min_trust) if min_trust is not None else None,
                max_trust=float(max_trust) if max_trust is not None else None,
                oldest_assessed=(
                    oldest.astimezone(timezone.utc).isoformat()
                    if oldest is not None
                    else None
                ),
                newest_assessed=(
                    newest.astimezone(timezone.utc).isoformat()
                    if newest is not None
                    else None
                ),
            )
        )

    # Apply deterministic ordering then limit
    cohorts.sort(key=lambda c: (c["source"], c["tier"]))
    cohorts = cohorts[:limit]

    # Total servers respecting the same source filter
    total_stmt = select(func.count()).select_from(McpServerRegistry)
    if source is not None:
        total_stmt = total_stmt.where(McpServerRegistry.registry_source == source)
    total_servers = db.execute(total_stmt).scalar_one()

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cohorts": cohorts,
        "total_servers": int(total_servers),
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session  # type: ignore

    # In‑memory SQLite engine for the self‑test
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    # Override the app's get_session dependency for the test
    def override_get_session() -> Session:  # pragma: no cover
        with TestSession() as s:
            yield s

    # Seed data: 5 rows, 2 sources, 3 tiers (one NULL tier)
    with TestSession() as sess:
        rows = [
            McpServerRegistry(
                server_id="s1",
                registry_source="src1",
                risk_tier="HIGH",
                trust_score=0.9,
                last_assessed=datetime(2023, 1, 1, tzinfo=timezone.utc),
                scan_count=1,
            ),
            McpServerRegistry(
                server_id="s2",
                registry_source="src1",
                risk_tier="HIGH",
                trust_score=0.8,
                last_assessed=datetime(2023, 1, 2, tzinfo=timezone.utc),
                scan_count=1,
            ),
            McpServerRegistry(
                server_id="s3",
                registry_source="src1",
                risk_tier="MEDIUM",
                trust_score=0.5,
                last_assessed=datetime(2023, 1, 3, tzinfo=timezone.utc),
                scan_count=1,
            ),
            McpServerRegistry(
                server_id="s4",
                registry_source="src1",
                risk_tier="MEDIUM",
                trust_score=0.6,
                last_assessed=datetime(2023, 1, 4, tzinfo=timezone.utc),
                scan_count=1,
            ),
            McpServerRegistry(
                server_id="s5",
                registry_source="src2",
                risk_tier=None,
                trust_score=0.7,
                last_assessed=datetime(2023, 1, 5, tzinfo=timezone.utc),
                scan_count=1,
            ),
        ]
        sess.add_all(rows)
        sess.commit()

        result = get_registry_tier_cohorts(sess)

    assert result["total_servers"] == 5, "total_servers mismatch"
    assert len(result["cohorts"]) == 3, "expected exactly 3 cohorts"
    # Find the UNASSAYED cohort
    unassayed = next(c for c in result["cohorts"] if c["tier"] == "UNASSAYED")
    assert unassayed["count"] == 1, "UNASSAYED cohort count mismatch"

    print("PASS")