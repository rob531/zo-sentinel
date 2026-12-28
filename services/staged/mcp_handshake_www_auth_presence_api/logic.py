"""logic.py -- data/computation for mcp_handshake_www_auth_presence_api.

Provides a single pure function that aggregates www_auth presence information
from McpHandshakeReading rows. Mirrors the exemplar style: imports the real
SQLAlchemy session and model classes, performs ORM queries, and returns a plain
dict suitable for FastAPI response models.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpHandshakeReading


def www_auth_presence_summary(db: Session) -> Dict:
    """Aggregate www_auth presence statistics.

    Returns a dict with:
        total_readings: int
        none: int               # www_auth is NULL or blank
        present: int            # non‑empty www_auth
        unknown: int            # observed_at is NULL (not yet observed)
        presence_rate: float   # present / total_readings
        distinct_www_auth_values: int
        by_value: List[Dict]    # each dict: {"www_auth": str, "count": int}
    """
    # total rows
    total = db.scalar(select(func.count()).select_from(McpHandshakeReading))

    # rows where www_auth is NULL or blank (after trimming)
    none = db.scalar(
        select(func.count()).where(
            (McpHandshakeReading.www_auth.is_(None))
            | (func.trim(McpHandshakeReading.www_auth) == "")
        )
    )

    # rows where www_auth is non‑empty
    present = db.scalar(
        select(func.count()).where(
            (McpHandshakeReading.www_auth.is_not(None))
            & (func.trim(McpHandshakeReading.www_auth) != "")
        )
    )

    # rows not yet observed (observed_at is NULL)
    unknown = db.scalar(
        select(func.count()).where(McpHandshakeReading.observed_at.is_(None))
    )

    # distinct non‑empty www_auth values
    distinct_vals = (
        db.execute(
            select(McpHandshakeReading.www_auth)
            .where(McpHandshakeReading.www_auth.is_not(None))
            .where(func.trim(McpHandshakeReading.www_auth) != "")
            .distinct()
        )
        .scalars()
        .all()
    )
    distinct_nonempty = [v for v in distinct_vals if v and v.strip()]
    distinct_count = len(distinct_nonempty)

    # count per distinct value
    by_value: List[Dict] = []
    for val in distinct_nonempty:
        cnt = db.scalar(
            select(func.count()).where(McpHandshakeReading.www_auth == val)
        )
        by_value.append({"www_auth": val, "count": int(cnt)})

    presence_rate = present / total if total else 0.0

    return {
        "total_readings": int(total),
        "none": int(none),
        "present": int(present),
        "unknown": int(unknown),
        "presence_rate": presence_rate,
        "distinct_www_auth_values": distinct_count,
        "by_value": by_value,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime

    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Build an in‑memory SQLite engine and session factory
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    # Override the app's get_session dependency for the test
    def get_test_session():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Create tables using the real Base metadata
    Base.metadata.create_all(bind=test_engine)

    # Minimal FastAPI app to host the dependency override (not used by the test
    # directly but mirrors the production pattern)
    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session

    # Seed the three required rows
    with TestSessionLocal() as db:
        now = datetime.datetime.utcnow()
        rows = [
            McpHandshakeReading(
                id=1,
                read_date=now,
                server_id=1,
                www_auth=None,
                observed_at=now,
                tool_count=0,
            ),
            McpHandshakeReading(
                id=2,
                read_date=now,
                server_id=2,
                www_auth="",
                observed_at=now,
                tool_count=0,
            ),
            McpHandshakeReading(
                id=3,
                read_date=now,
                server_id=3,
                www_auth="Bearer realm=x",
                observed_at=now,
                tool_count=0,
            ),
        ]
        db.add_all(rows)
        db.commit()

        # Run the computation
        result = www_auth_presence_summary(db)

    # Assertions per acceptance criteria
    assert result["total_readings"] == 3
    assert result["none"] == 2
    assert result["present"] == 1
    assert abs(result["presence_rate"] - (1 / 3)) < 1e-9
    print("PASS")