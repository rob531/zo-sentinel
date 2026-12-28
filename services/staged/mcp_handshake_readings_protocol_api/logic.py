"""logic.py -- protocol-version aggregation for MCP handshake readings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def protocol_version_summary(db: Session) -> Dict[str, Any]:
    """Return reading counts and average tool counts grouped by protocol version."""
    protocol_version = McpHandshakeReading.protocol_version
    unknown_condition = or_(
        protocol_version.is_(None),
        func.lower(func.trim(protocol_version)) == "unknown",
        func.trim(protocol_version) == "",
    )
    version_label = case(
        (unknown_condition, "unknown"),
        else_=protocol_version,
    )

    grouped_rows = db.execute(
        select(
            version_label.label("protocol_version"),
            func.count().label("reading_count"),
            func.avg(McpHandshakeReading.tool_count).label("avg_tool_count"),
        )
        .group_by(version_label)
    ).all()

    unknown_count = int(
        db.execute(
            select(
                func.coalesce(
                    func.sum(case((unknown_condition, 1), else_=0)),
                    0,
                )
            )
        ).scalar()
        or 0
    )

    versions: List[Dict[str, Any]] = []
    for version, reading_count, avg_tool_count in grouped_rows:
        versions.append(
            {
                "protocol_version": version or "unknown",
                "reading_count": int(reading_count),
                "avg_tool_count": float(avg_tool_count or 0),
                "unknown_count": unknown_count,
            }
        )

    total_readings = sum(item["reading_count"] for item in versions)
    return {
        "versions": versions,
        "total_readings": total_readings,
    }


protocol_version_readings = protocol_version_summary
protocol_version_counts = protocol_version_summary
get_protocol_version_summary = protocol_version_summary
get_protocol_version_readings = protocol_version_summary


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestingSessionLocal = sessionmaker(bind=test_engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    protocol_version="2024-11-05",
                    tool_count=4,
                ),
                McpHandshakeReading(
                    id=2,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    protocol_version="2024-11-05",
                    tool_count=6,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    protocol_version=None,
                    tool_count=5,
                ),
            ]
        )
        session.commit()

        def override_get_session():
            with TestingSessionLocal() as session:
                yield session

        that_app = FastAPI()

        @that_app.get("/api/handshakes/protocol-versions")
        def protocol_versions_endpoint(db: Session = Depends(get_session)):
            return protocol_version_summary(db)

        that_app.dependency_overrides[get_session] = override_get_session

        with TestingSessionLocal() as session:
            result = protocol_version_summary(session)

        assert result["total_readings"] == 3
        by_version = {
            item["protocol_version"]: item for item in result["versions"]
        }
        assert by_version["2024-11-05"]["reading_count"] == 2
        assert by_version["2024-11-05"]["avg_tool_count"] == 5.0
        assert by_version["2024-11-05"]["unknown_count"] == 1

    print("PASS")