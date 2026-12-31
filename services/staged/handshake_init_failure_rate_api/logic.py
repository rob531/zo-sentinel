"""Logic for the handshake initialization failure-rate API."""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


def get_handshake_init_failure_rate(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return handshake failure/degradation counts grouped by date and source."""
    filters = []
    if source is not None:
        filters.append(McpHandshakeReading.source == source)

    init_failure = case(
        (
            or_(
                McpHandshakeReading.init_status.is_(None),
                McpHandshakeReading.init_status != 200,
            ),
            1,
        ),
        else_=0,
    )
    tool_degraded = case(
        (
            and_(
                McpHandshakeReading.init_status == 200,
                McpHandshakeReading.tools_status != 200,
            ),
            1,
        ),
        else_=0,
    )
    successful_tool_count = case(
        (
            and_(
                McpHandshakeReading.init_status == 200,
                McpHandshakeReading.tools_status == 200,
            ),
            McpHandshakeReading.tool_count,
        )
    )

    rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.source,
            func.count(McpHandshakeReading.id).label("total"),
            func.sum(init_failure).label("init_failures"),
            func.sum(tool_degraded).label("tool_degraded"),
            func.avg(successful_tool_count).label("avg_tool_count"),
        )
        .where(*filters)
        .group_by(McpHandshakeReading.read_date, McpHandshakeReading.source)
        .order_by(McpHandshakeReading.read_date, McpHandshakeReading.source)
    ).all()

    series = []
    totals = {
        "total": 0,
        "init_failures": 0,
        "tool_degraded": 0,
    }
    for read_date, _row_source, total, init_failures, degraded, average in rows:
        total_count = int(total or 0)
        failure_count = int(init_failures or 0)
        degraded_count = int(degraded or 0)
        average_value = float(average or 0.0)

        series.append(
            {
                "read_date": read_date.isoformat()
                if hasattr(read_date, "isoformat")
                else str(read_date),
                "total": total_count,
                "init_failures": failure_count,
                "tool_degraded": degraded_count,
                "avg_tool_count": f"{average_value:.2f}",
            }
        )
        totals["total"] += total_count
        totals["init_failures"] += failure_count
        totals["tool_degraded"] += degraded_count

    return {"source": source, "series": series, "totals": totals}


# Compatibility aliases for callers using the service or computation naming.
handshake_init_failure_rate = get_handshake_init_failure_rate
compute_handshake_init_failure_rate = get_handshake_init_failure_rate


if __name__ == "__main__":
    from datetime import date
    from typing import Iterator

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_db = TestSession()

    test_db.add_all(
        [
            McpHandshakeReading(
                server_id="server-1",
                read_date=date(2025, 1, 1),
                init_status=200,
                tools_status=200,
                tool_count=3,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-2",
                read_date=date(2025, 1, 1),
                init_status=200,
                tools_status=200,
                tool_count=4,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-3",
                read_date=date(2025, 1, 2),
                init_status=200,
                tools_status=200,
                tool_count=5,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-4",
                read_date=date(2025, 1, 1),
                init_status=500,
                tools_status=500,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-5",
                read_date=date(2025, 1, 1),
                init_status=500,
                tools_status=500,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-6",
                read_date=date(2025, 1, 2),
                init_status=500,
                tools_status=500,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-7",
                read_date=date(2025, 1, 2),
                init_status=200,
                tools_status=500,
                tool_count=2,
                source="seed",
            ),
            McpHandshakeReading(
                server_id="server-8",
                read_date=date(2025, 1, 2),
                init_status=200,
                tools_status=500,
                tool_count=3,
                source="seed",
            ),
        ]
    )
    test_db.commit()

    def override_get_session() -> Iterator[Session]:
        yield test_db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/init-failure-rate")
    def init_failure_rate(
        source: Optional[str] = None, db: Session = Depends(get_session)
    ) -> Dict[str, Any]:
        return get_handshake_init_failure_rate(db, source)

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/init-failure-rate")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["total"] == 8
        assert payload["totals"]["init_failures"] == 3
        assert payload["totals"]["tool_degraded"] == 2
        assert len({item["read_date"] for item in payload["series"]}) == 2

    print("PASS")