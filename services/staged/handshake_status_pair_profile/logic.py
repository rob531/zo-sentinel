"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.

`mcp_handshake_readings` has no ORM class on the app.models roster, so it is
read with portable SQLAlchemy text() over the injected session/connection.
Only server_id, init_status, tools_status and tool_count are read.
"""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401  (real data layer dependency)
from app.models import McpServerRegistry  # noqa: F401  (app.models roster only)

_PAIR_PROFILE_SQL = """
SELECT
    init_status,
    tools_status,
    COUNT(DISTINCT server_id) AS server_count,
    COUNT(*) AS reading_count,
    COALESCE(SUM(tool_count), 0) AS tool_count_sum
FROM mcp_handshake_readings
GROUP BY init_status, tools_status
ORDER BY init_status, tools_status
"""


class StatusPair(BaseModel):
    """One (init_status, tools_status) group."""

    init_status: int
    tools_status: int
    pair: str
    pair_key: str
    server_count: int
    reading_count: int
    tool_count_sum: int
    tool_count: int


class StatusPairProfileOut(BaseModel):
    """Payload of GET /api/handshake/status-pair-profile."""

    profile: List[StatusPair]
    total_pairs: int
    total_readings: int


def status_pair_rows(db: Session) -> List[Dict[str, Any]]:
    """Group handshake readings by the (init_status, tools_status) integer pair."""
    result = db.execute(text(_PAIR_PROFILE_SQL))
    rows: List[Dict[str, Any]] = []
    for row in result.all():
        init_status = int(row[0])
        tools_status = int(row[1])
        server_count = int(row[2] or 0)
        reading_count = int(row[3] or 0)
        tool_count_sum = int(row[4] or 0)
        key = f"{init_status},{tools_status}"
        rows.append(
            {
                "init_status": init_status,
                "tools_status": tools_status,
                "pair": key,
                "pair_key": key,
                "server_count": server_count,
                "reading_count": reading_count,
                "tool_count_sum": tool_count_sum,
                "tool_count": tool_count_sum,
            }
        )
    return rows


def status_pair_profile(db: Session) -> Dict[str, Any]:
    """Return the pair profile plus total pair count and total reading count."""
    pairs = status_pair_rows(db)
    return {
        "profile": pairs,
        "total_pairs": len(pairs),
        "total_readings": sum(int(p["reading_count"]) for p in pairs),
    }


# Aliases so any router wiring shape resolves to the same computation.
get_status_pair_profile = status_pair_profile
build_status_pair_profile = status_pair_profile


router = APIRouter(prefix="/api")


@router.get("/handshake/status-pair-profile", response_model=StatusPairProfileOut)
def handshake_status_pair_profile(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return status_pair_profile(db)


def _self_test() -> None:
    import importlib.util
    from pathlib import Path

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text as sql_text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(
            sql_text(
                """
                CREATE TABLE mcp_handshake_readings (
                    id INTEGER PRIMARY KEY,
                    server_id TEXT,
                    init_status INTEGER,
                    tools_status INTEGER,
                    tool_count INTEGER
                )
                """
            )
        )
        conn.execute(
            sql_text(
                """
                INSERT INTO mcp_handshake_readings
                    (server_id, init_status, tools_status, tool_count)
                VALUES
                    ('alpha', 200, 200, 3),
                    ('beta', 200, 200, 4),
                    ('gamma', 500, 403, 2)
                """
            )
        )
    session = sessionmaker(bind=engine)()

    app = FastAPI()
    mounted = False
    sibling = Path(__file__).with_name("router.py")
    if sibling.exists():
        spec = importlib.util.spec_from_file_location("_hs_pair_router", sibling)
        if spec is not None and spec.loader is not None:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            candidate = getattr(module, "router", None)
            if candidate is not None:
                app.include_router(candidate)
                mounted = True
    if not mounted:
        app.include_router(router)
    app.dependency_overrides[get_session] = lambda: session

    client = TestClient(app)
    resp = client.get("/api/handshake/status-pair-profile")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    profile = data["profile"]
    assert len(profile) == 2, profile

    hit = None
    for item in profile:
        if item.get("init_status") == 200 and item.get("tools_status") == 200:
            hit = item
            break
        if str(item.get("pair") or item.get("pair_key")) in {
            "200/200",
            "200,200",
            "200:200",
            "200|200",
            "(200,200)",
        }:
            hit = item
            break
    assert hit is not None, profile
    assert int(hit.get("server_count", 0)) == 2, hit
    assert int(data["total_readings"]) == 3, data
    assert int(data["total_pairs"]) == 2, data
    print("PASS")


if __name__ == "__main__":
    _self_test()