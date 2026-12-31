from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Query
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _date_key(value: Any) -> str:
    """Return a stable YYYY-MM-DD key for date and string values."""
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


def _as_server_id(value: Any) -> str:
    return str(value) if value is not None else ""


def compute_sha_dup_rate(
    db: Session, read_date: Optional[str] = None
) -> Dict[str, Any]:
    """Compute SHA duplication metrics for one snapshot read date.

    When read_date is omitted, the most recent available read date is used.
    Duplicate SHA values are those occurring more than once.  The duplicate
    ratio is the proportion of rows belonging to repeated SHA values.
    """
    date_rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            func.count(),
            func.count(distinct(McpToolListSnapshot.tool_sha256)),
        )
        .group_by(McpToolListSnapshot.read_date)
    ).all()

    grouped_counts = db.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_sha256,
            func.count(),
        )
        .where(McpToolListSnapshot.tool_sha256.is_not(None))
        .group_by(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_sha256,
        )
        .having(func.count() > 1)
    ).all()

    if read_date is None:
        if not date_rows:
            return {
                "read_date": None,
                "total_tools": 0,
                "distinct_sha256": 0,
                "dup_sha256_count": 0,
                "duplicate_ratio": 0.0,
                "top_duplicates": [],
            }
        selected_key = max(
            (_date_key(row[0]), row[0]) for row in date_rows
        )[1]
    else:
        selected_key = read_date
        selected_key_text = _date_key(selected_key)
        matching = [
            row[0]
            for row in date_rows
            if _date_key(row[0]) == selected_key_text
        ]
        if matching:
            selected_key = matching[0]

    selected_key_text = _date_key(selected_key)

    total_tools = 0
    distinct_sha256 = 0
    for row_date, row_total, row_distinct in date_rows:
        if _date_key(row_date) == selected_key_text:
            total_tools = int(row_total or 0)
            distinct_sha256 = int(row_distinct or 0)
            break

    duplicate_counts: List[tuple[Any, str, int]] = []
    for row_date, tool_sha256, count in grouped_counts:
        if _date_key(row_date) != selected_key_text:
            continue
        duplicate_counts.append((tool_sha256, str(tool_sha256), int(count or 0)))

    duplicate_counts.sort(key=lambda item: (-item[2], item[1]))
    top_counts = duplicate_counts[:10]

    top_duplicates: List[Dict[str, Any]] = []
    if top_counts:
        sha_values = [item[0] for item in top_counts]
        detail_rows = db.execute(
            select(
                McpToolListSnapshot.read_date,
                McpToolListSnapshot.tool_sha256,
                McpToolListSnapshot.server_id,
                McpToolListSnapshot.tool_name,
            ).where(McpToolListSnapshot.tool_sha256.in_(sha_values))
        ).all()

        details: Dict[str, Dict[str, set[str]]] = {}
        for row_date, tool_sha256, server_id, tool_name in detail_rows:
            if _date_key(row_date) != selected_key_text:
                continue
            key = str(tool_sha256)
            entry = details.setdefault(key, {"server_ids": set(), "tool_names": set()})
            if server_id is not None:
                entry["server_ids"].add(_as_server_id(server_id))
            if tool_name is not None:
                entry["tool_names"].add(str(tool_name))

        for tool_sha256, sha_text, count in top_counts:
            entry = details.get(sha_text, {"server_ids": set(), "tool_names": set()})
            top_duplicates.append(
                {
                    "tool_sha256": tool_sha256,
                    "count": count,
                    "server_ids": sorted(entry["server_ids"]),
                    "tool_names": sorted(entry["tool_names"]),
                }
            )

    dup_sha256_count = len(top_counts)
    duplicate_ratio = (
        (total_tools - distinct_sha256) / total_tools if total_tools else 0.0
    )

    return {
        "read_date": selected_key,
        "total_tools": total_tools,
        "distinct_sha256": distinct_sha256,
        "dup_sha256_count": dup_sha256_count,
        "duplicate_ratio": duplicate_ratio,
        "top_duplicates": top_duplicates,
    }


sha_dup_rate = compute_sha_dup_rate
get_sha_dup_rate = compute_sha_dup_rate


app = FastAPI()


@app.get("/api/tool-snapshots/sha-dup-rate")
def sha_dup_rate_api(
    read_date: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_sha_dup_rate(db, read_date=read_date)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    read_date="2025-01-01",
                    tool_name="alpha",
                    tool_sha256="sha-a",
                    observed_at=datetime(2025, 1, 1, 0, 0, 0),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-2",
                    read_date="2025-01-01",
                    tool_name="alpha",
                    tool_sha256="sha-a",
                    observed_at=datetime(2025, 1, 1, 0, 1, 0),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-3",
                    read_date="2025-01-01",
                    tool_name="alpha",
                    tool_sha256="sha-a",
                    observed_at=datetime(2025, 1, 1, 0, 2, 0),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-1",
                    read_date="2025-01-02",
                    tool_name="beta",
                    tool_sha256="sha-b",
                    observed_at=datetime(2025, 1, 2, 0, 0, 0),
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id="server-2",
                    read_date="2025-01-02",
                    tool_name="gamma",
                    tool_sha256="sha-c",
                    observed_at=datetime(2025, 1, 2, 0, 1, 0),
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()

        @test_app.get("/api/tool-snapshots/sha-dup-rate")
        def test_endpoint(
            read_date: Optional[str] = Query(default=None),
            db: Session = Depends(get_session),
        ) -> Dict[str, Any]:
            return compute_sha_dup_rate(db, read_date=read_date)

        test_app.dependency_overrides[get_session] = lambda: session
        response = TestClient(test_app).get(
            "/api/tool-snapshots/sha-dup-rate",
            params={"read_date": "2025-01-01"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_tools"] == 3
        assert payload["distinct_sha256"] == 1
        assert 0.0 <= payload["duplicate_ratio"] <= 1.0
        assert payload["top_duplicates"][0]["count"] == 3

    print("PASS")