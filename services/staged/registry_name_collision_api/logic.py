"""logic.py -- data/computation layer for the registry name‑collision detection API.

Provides a pure function that can be called directly from a FastAPI router
or from unit‑tests.  All data access is performed through the real application
SQLAlchemy session and model classes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_name_collisions(
    db: Session,
    *,
    limit: int = 50,
    offset: int = 0,
    tier: Optional[str] = None,
) -> Dict[str, Any]:
    """Return groups of servers that share the same (case‑insensitive, trimmed) name.

    The result structure matches the response model used by the router:

    {
        "total_groups": int,
        "groups": [
            {
                "name_key": str,
                "server_count": int,
                "distinct_tiers": int,
                "tiers": [str, ...],
                "members": [
                    {
                        "server_id": str,
                        "name": str,
                        "risk_tier": str | None,
                        "verdict": str | None,
                        "last_scanned": str | None,
                    },
                    ...
                ],
            },
            ...
        ],
        "limit": int,
        "offset": int,
        "meta": {
            "disclaimer": "risk labels are 'automated heuristic estimations', "
                          "'not statements of fact', not a security audit or advice."
        },
    }

    Args:
        db: SQLAlchemy Session (provided by FastAPI dependency).
        limit: Maximum number of groups to return.
        offset: Number of groups to skip before returning results.
        tier: Optional filter – only servers whose ``risk_tier`` matches this
              value are considered when forming groups.

    Returns:
        A dictionary ready for JSON serialisation.
    """
    # ------------------------------------------------------------------ #
    # 1️⃣  Build the grouping query – groups with more than one member.
    # ------------------------------------------------------------------ #
    name_key_expr = func.lower(func.trim(McpServerRegistry.name)).label("name_key")
    group_stmt = (
        select(name_key_expr, func.count().label("server_count"))
        .group_by(name_key_expr)
        .having(func.count() > 1)
        .order_by(func.count().desc(), literal_column("name_key").asc())
    )
    if tier is not None:
        group_stmt = group_stmt.where(McpServerRegistry.risk_tier == tier)

    group_rows = db.execute(group_stmt).all()
    total_groups = len(group_rows)

    # ------------------------------------------------------------------ #
    # 2️⃣  Apply pagination.
    # ------------------------------------------------------------------ #
    paged_rows = group_rows[offset : offset + limit]

    groups: List[Dict[str, Any]] = []

    for name_key, server_count in paged_rows:
        # ------------------------------------------------------------------ #
        # 3️⃣  Fetch members belonging to the current name key.
        # ------------------------------------------------------------------ #
        member_stmt = select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
            McpServerRegistry.last_scanned,
        ).where(func.lower(func.trim(McpServerRegistry.name)) == name_key)
        if tier is not None:
            member_stmt = member_stmt.where(McpServerRegistry.risk_tier == tier)

        member_rows = db.execute(member_stmt).all()

        # ------------------------------------------------------------------ #
        # 4️⃣  Assemble tier information and member payloads.
        # ------------------------------------------------------------------ #
        tier_set = {row.risk_tier for row in member_rows if row.risk_tier}
        tiers = sorted(tier_set)

        members = [
            {
                "server_id": row.server_id,
                "name": row.name,
                "risk_tier": row.risk_tier,
                "verdict": row.verdict,
                "last_scanned": (
                    row.last_scanned.isoformat() if row.last_scanned is not None else None
                ),
            }
            for row in member_rows
        ]

        groups.append(
            {
                "name_key": name_key,
                "server_count": server_count,
                "distinct_tiers": len(tier_set),
                "tiers": tiers,
                "members": members,
            }
        )

    return {
        "total_groups": total_groups,
        "groups": groups,
        "limit": limit,
        "offset": offset,
        "meta": {
            "disclaimer": (
                "risk labels are 'automated heuristic estimations', "
                "'not statements of fact', not a security audit or advice."
            )
        },
    }


# ---------------------------------------------------------------------- #
# Self‑test -------------------------------------------------------------- #
# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite database, seeds it with the
    # minimal rows required by the acceptance criteria and exercises the
    # ``get_name_collisions`` function.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base used by the application models.
    from app.db import Base  # type: ignore

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)
    with SessionLocal() as session:
        # Seed data: two colliding names with different tiers, one unique name.
        rows = [
            McpServerRegistry(
                server_id="srv-1",
                name="GitHub MCP",
                risk_tier="HIGH",
                verdict=None,
                last_scanned=None,
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="GitHub MCP",
                risk_tier="LOW",
                verdict=None,
                last_scanned=None,
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Unique Server",
                risk_tier="MEDIUM",
                verdict=None,
                last_scanned=None,
            ),
        ]
        session.add_all(rows)
        session.commit()

        result = get_name_collisions(session, limit=10, offset=0)

        assert result["total_groups"] == 1, "expected exactly one colliding group"
        group = result["groups"][0]
        assert group["server_count"] == 2, "group should contain two members"
        assert len(group["members"]) == 2, "members length mismatch"
        assert group["distinct_tiers"] == 2, "distinct tier count mismatch"
        # The unique server must not appear in any group.
        member_ids = {m["server_id"] for m in group["members"]}
        assert "srv-3" not in member_ids, "unique server incorrectly included"

        print("PASS")