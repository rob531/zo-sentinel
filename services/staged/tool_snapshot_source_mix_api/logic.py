"""logic.py -- data/computation for tool_snapshot_source_mix_api.

Provides a pure function that aggregates rows from McpToolListSnapshot
by source, counting rows and distinct server IDs, and computing each
source's share of the total rows.  The function is exercised directly
by the router and by the __main__ self‑test.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


def compute_source_mix(
    db: Session,
    *,
    days: int,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Return aggregation of tool‑list snapshots for the past *days*.

    The result shape matches the Pydantic model used by the router:

    {
        "days": int,
        "total_rows": int,
        "sources": [
            {
                "source": str,
                "rows": int,
                "server_count": int,
                "share_pct": float,
            },
            ...
        ],
    }

    If *source* is provided, only that source is included.
    """
    cutoff: datetime = datetime.utcnow() - timedelta(days=days)

    stmt = (
        select(
            McpToolListSnapshot.source,
            func.count().label("rows"),
            func.count(func.distinct(McpToolListSnapshot.server_id)).label(
                "server_count"
            ),
        )
        .where(McpToolListSnapshot.read_date >= cutoff)
    )
    if source is not None:
        stmt = stmt.where(McpToolListSnapshot.source == source)

    stmt = stmt.group_by(McpToolListSnapshot.source)

    rows = db.execute(stmt).all()

    total_rows = sum(int(r[1]) for r in rows)

    sources: List[Dict[str, object]] = []
    for src, cnt, srv_cnt in rows:
        cnt_int = int(cnt)
        srv_int = int(srv_cnt)
        share = (cnt_int / total_rows * 100) if total_rows else 0.0
        sources.append(
            {
                "source": src,
                "rows": cnt_int,
                "server_count": srv_int,
                "share_pct": round(share, 2),
            }
        )

    return {"days": days, "total_rows": total_rows, "sources": sources}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db: Session = SessionLocal()

    now = datetime.utcnow()

    # Seed three rows: two sources, three distinct server_ids
    seed = [
        McpToolListSnapshot(
            id=1,
            server_id=1,
            read_date=now,
            tool_name="tool_a",
            title="title_a",
            description="desc_a",
            param_names="param_a",
            annotations="anno_a",
            tool_sha256="sha256_a",
            source="src_one",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=2,
            server_id=2,
            read_date=now,
            tool_name="tool_b",
            title="title_b",
            description="desc_b",
            param_names="param_b",
            annotations="anno_b",
            tool_sha256="sha256_b",
            source="src_one",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=3,
            server_id=3,
            read_date=now,
            tool_name="tool_c",
            title="title_c",
            description="desc_c",
            param_names="param_c",
            annotations="anno_c",
            tool_sha256="sha256_c",
            source="src_two",
            observed_at=now,
        ),
    ]

    for obj in seed:
        db.add(obj)
    db.commit()

    result = compute_source_mix(db, days=1)

    assert result["total_rows"] == 3
    assert len(result["sources"]) == 2

    src_one = next(s for s in result["sources"] if s["source"] == "src_one")
    assert src_one["rows"] == 2
    assert src_one["server_count"] == 2

    total_share = sum(s["share_pct"] for s in result["sources"])
    assert abs(total_share - 100.0) < 0.01

    print("PASS")