"""logic.py -- data/computation for the registry_verdict_tier_crosstab_api service.

Provides a single pure function that operates over a SQLAlchemy Session.
The function is exercised directly in the __main__ self‑test which creates an
in‑memory SQLite database, seeds it with representative rows and validates the
output shape and counts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_registry_verdict_tier_crosstab(
    db: Session,
    source: Optional[str] = None,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Return a cross‑tabulation of verdicts vs risk tiers.

    The result dictionary matches the contract described in the service spec:

    {
        "total": int,
        "by_verdict": {verdict: count, ...},
        "crosstab": [{"verdict": str, "risk_tier": str, "count": int}, ...],
        "by_source": [
            {"registry_source": str, "verdict": str, "risk_tier": str, "count": int},
            ...
        ],
        "unclassified": int,
    }

    * ``source`` – optional filter on ``registry_source``.
    * ``limit`` – optional maximum number of rows returned in the ``crosstab``
      and ``by_source`` lists.
    """
    # Base filter
    base_where = []
    if source is not None:
        base_where.append(McpServerRegistry.registry_source == source)

    # ------------------------------------------------------------------ total
    total_stmt = select(func.count()).select_from(McpServerRegistry)
    if base_where:
        total_stmt = total_stmt.where(*base_where)
    total = db.scalar(total_stmt) or 0

    # --------------------------------------------------------------- unclassified
    unclassified_stmt = (
        select(func.count())
        .select_from(McpServerRegistry)
        .where(McpServerRegistry.risk_tier.is_(None))
    )
    if base_where:
        unclassified_stmt = unclassified_stmt.where(*base_where)
    unclassified = db.scalar(unclassified_stmt) or 0

    # --------------------------------------------------------------- by_verdict
    by_verdict_stmt = (
        select(McpServerRegistry.verdict, func.count())
        .group_by(McpServerRegistry.verdict)
    )
    if base_where:
        by_verdict_stmt = by_verdict_stmt.where(*base_where)
    by_verdict_rows = db.execute(by_verdict_stmt).all()
    by_verdict: Dict[str, int] = {
        verdict or "unknown": int(cnt) for verdict, cnt in by_verdict_rows
    }

    # --------------------------------------------------------------- crosstab (verdict x risk_tier)
    crosstab_stmt = (
        select(
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            func.count(),
        )
        .where(McpServerRegistry.risk_tier.is_not(None))
        .group_by(McpServerRegistry.verdict, McpServerRegistry.risk_tier)
    )
    if base_where:
        crosstab_stmt = crosstab_stmt.where(*base_where)
    crosstab_rows = db.execute(crosstab_stmt).all()
    crosstab: List[Dict[str, Any]] = [
        {
            "verdict": verdict,
            "risk_tier": risk_tier,
            "count": int(cnt),
        }
        for verdict, risk_tier, cnt in crosstab_rows
    ]

    # --------------------------------------------------------------- by_source breakdown
    by_source_stmt = (
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            func.count(),
        )
        .group_by(
            McpServerRegistry.registry_source,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
        )
    )
    if base_where:
        by_source_stmt = by_source_stmt.where(*base_where)
    by_source_rows = db.execute(by_source_stmt).all()
    by_source: List[Dict[str, Any]] = [
        {
            "registry_source": src,
            "verdict": verdict,
            "risk_tier": risk_tier,
            "count": int(cnt),
        }
        for src, verdict, risk_tier, cnt in by_source_rows
    ]

    # Apply optional limit
    if limit is not None:
        crosstab = crosstab[:limit]
        by_source = by_source[:limit]

    return {
        "total": int(total),
        "by_verdict": by_verdict,
        "crosstab": crosstab,
        "by_source": by_source,
        "unclassified": int(unclassified),
    }


# --------------------------------------------------------------------------- self‑test
if __name__ == "__main__":
    from datetime import datetime
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base used by the real models
    from app.db import Base  # type: ignore

    # Build a temporary FastAPI app to host the overridden dependency
    test_app = FastAPI()

    # In‑memory SQLite engine
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Create tables
    Base.metadata.create_all(bind=engine)

    # Dependency override
    def get_test_session() -> Session:
        with SessionLocal() as sess:
            yield sess

    test_app.dependency_overrides[get_session] = get_test_session

    # Seed data
    with SessionLocal() as sess:
        rows = [
            McpServerRegistry(
                server_id="s1",
                verdict="clean",
                risk_tier="low",
                registry_source="srcA",
                last_seen=datetime.utcnow(),
            ),
            McpServerRegistry(
                server_id="s2",
                verdict="malicious",
                risk_tier="high",
                registry_source="srcA",
                last_seen=datetime.utcnow(),
            ),
            McpServerRegistry(
                server_id="s3",
                verdict="suspicious",
                risk_tier="medium",
                registry_source="srcB",
                last_seen=datetime.utcnow(),
            ),
            McpServerRegistry(
                server_id="s4",
                verdict="clean",
                risk_tier="low",
                registry_source="srcB",
                last_seen=datetime.utcnow(),
            ),
            McpServerRegistry(
                server_id="s5",
                verdict="malicious",
                risk_tier=None,
                registry_source="srcC",
                last_seen=datetime.utcnow(),
            ),
        ]
        sess.add_all(rows)
        sess.commit()

        # Run the computation
        result = get_registry_verdict_tier_crosstab(sess)

    # Assertions per acceptance criteria
    assert result["total"] == 5, f"expected total 5, got {result['total']}"
    assert result["unclassified"] == 1, f"expected unclassified 1, got {result['unclassified']}"
    # Verify a known verdict/risk_tier pair appears with count 1
    pair = next(
        (
            entry
            for entry in result["crosstab"]
            if entry["verdict"] == "suspicious"
            and entry["risk_tier"] == "medium"
            and entry["count"] == 1
        ),
        None,
    )
    assert pair is not None, "expected verdict/risk_tier pair not found"
    print("PASS")