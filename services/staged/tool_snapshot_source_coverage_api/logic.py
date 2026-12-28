from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _iso8601(value: Any) -> str | None:
    """Return a database timestamp in a parseable ISO 8601 representation."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).isoformat()

    text = str(value)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        return datetime.fromisoformat(normalized).isoformat()
    except ValueError:
        return text


def source_coverage(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Compute per-source snapshot coverage from the real snapshot table."""
    rows = db.execute(
        select(
            McpToolListSnapshot.source,
            func.count(),
            func.count(func.distinct(McpToolListSnapshot.server_id)),
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
            func.min(McpToolListSnapshot.observed_at),
            func.max(McpToolListSnapshot.observed_at),
        )
        .group_by(McpToolListSnapshot.source)
        .order_by(McpToolListSnapshot.source)
    ).all()

    sources = [
        {
            "source": source or "unknown",
            "rows": int(row_count),
            "servers": int(server_count),
            "tools": int(tool_count),
            "first_observed_at": _iso8601(first_observed_at),
            "last_observed_at": _iso8601(last_observed_at),
        }
        for source, row_count, server_count, tool_count, first_observed_at, last_observed_at in rows
    ]

    return {
        "sources": sources,
        "total_sources": len(sources),
        "total_rows": sum(item["rows"] for item in sources),
    }


get_source_coverage = source_coverage


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/snapshots/source-coverage")
    def coverage_endpoint(db: Session = Depends(get_session)):
        return source_coverage(db)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-1",
                    read_date=datetime(2025, 1, 1),
                    tool_name="tool-a",
                    source="registry",
                    observed_at=datetime(2025, 1, 1, 1),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-1",
                    read_date=datetime(2025, 1, 2),
                    tool_name="tool-b",
                    source="registry",
                    observed_at=datetime(2025, 1, 2, 1),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-2",
                    read_date=datetime(2025, 1, 3),
                    tool_name="tool-c",
                    source="registry",
                    observed_at=datetime(2025, 1, 3, 1),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-3",
                    read_date=datetime(2025, 1, 4),
                    tool_name="tool-d",
                    source="registry",
                    observed_at=datetime(2025, 1, 4, 1),
                ),
                McpToolListSnapshot(
                    id=5,
                    server_id="server-1",
                    read_date=datetime(2025, 1, 5),
                    tool_name="tool-a",
                    source="directory",
                    observed_at=datetime(2025, 1, 5, 1),
                ),
                McpToolListSnapshot(
                    id=6,
                    server_id="server-4",
                    read_date=datetime(2025, 1, 6),
                    tool_name="tool-e",
                    source="directory",
                    observed_at=datetime(2025, 1, 6, 1),
                ),
            ]
        )
        session.commit()

        result = source_coverage(session)

    assert result["total_sources"] == 2
    assert result["total_rows"] == 6
    registry = next(item for item in result["sources"] if item["source"] == "registry")
    assert registry["servers"] == 3
    assert registry["tools"] == 4
    for item in result["sources"]:
        assert datetime.fromisoformat(item["first_observed_at"])
        assert datetime.fromisoformat(item["last_observed_at"])

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()