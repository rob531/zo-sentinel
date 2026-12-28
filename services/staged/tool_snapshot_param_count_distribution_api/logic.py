"""logic.py -- data/computation for tool_snapshot_param_count_distribution_api.

Provides a pure function that, given a SQLAlchemy Session, returns a
distribution of tools grouped by the number of parameters they expose.
The function operates on the real `McpToolListSnapshot` model from the
application's database schema.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def param_count_distribution(db: Session) -> Dict[str, object]:
    """Return a distribution of tools by the length of their `param_names`.

    The result shape matches the contract expected by the router:

    {
        "total_tools": int,               # distinct tool names across all snapshots
        "bands": [                        # one entry per distinct param count
            {
                "param_count": int,
                "tool_count": int,        # distinct tool names in this band
                "server_count": int,      # distinct server IDs in this band
            },
            ...
        ],
    }

    The implementation fetches all snapshots and performs the grouping in
    Python so it works on any backend (Postgres, SQLite, etc.) without
    relying on DB‑specific JSON functions.
    """
    rows = db.execute(
        select(
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
        )
    ).all()

    # band -> (set of tool_names, set of server_ids)
    band_map: Dict[int, tuple[set[str], set[int]]] = defaultdict(
        lambda: (set(), set())
    )
    all_tools: set[str] = set()

    for tool_name, server_id, param_names in rows:
        # Normalise JSON column to a Python list
        if param_names is None:
            param_list: List[object] = []
        elif isinstance(param_names, str):
            try:
                param_list = json.loads(param_names)
            except json.JSONDecodeError:
                param_list = []
        else:
            param_list = list(param_names)  # assume already iterable

        param_count = len(param_list)
        tools_set, servers_set = band_map[param_count]
        tools_set.add(tool_name)
        servers_set.add(server_id)
        all_tools.add(tool_name)

    bands = [
        {
            "param_count": pc,
            "tool_count": len(tools),
            "server_count": len(servers),
        }
        for pc, (tools, servers) in sorted(band_map.items())
    ]

    return {"total_tools": len(all_tools), "bands": bands}


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build an in‑memory SQLite engine compatible with the app's Base metadata
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import the Base that holds the metadata (defined in app.db)
    from app.db import Base  # noqa: E402

    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()

    # Seed three distinct tool snapshots with 0, 1, and 2 parameters
    snapshots = [
        McpToolListSnapshot(
            read_date=datetime.utcnow(),
            server_id=1,
            tool_name="tool_zero",
            param_names=[],
        ),
        McpToolListSnapshot(
            read_date=datetime.utcnow(),
            server_id=2,
            tool_name="tool_one",
            param_names=["param_a"],
        ),
        McpToolListSnapshot(
            read_date=datetime.utcnow(),
            server_id=3,
            tool_name="tool_two",
            param_names=["param_a", "param_b"],
        ),
    ]

    session.add_all(snapshots)
    session.commit()

    # Run the core logic
    result = param_count_distribution(session)

    # Assertions per the acceptance criteria
    assert result["total_tools"] == 3, "total tool count mismatch"
    zero_band = next(
        (b for b in result["bands"] if b["param_count"] == 0), None
    )
    assert zero_band is not None, "zero‑param band missing"
    assert zero_band["tool_count"] == 1, "zero‑param band tool count mismatch"

    print("PASS")