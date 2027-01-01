"""logic.py -- handshake negotiation status/error rates per source.

Reads the real `mcp_handshake_readings` table through the app data layer
(`app.db` session + `app.models` ORM). No inline/stub models, no raw SQL.

`init_status` / `tools_status` are integers: 0 means success, any non-zero
value is an error, NULL is ignored in both numerator and denominator.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import DateTime, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


# --------------------------------------------------------------------------- models


class SourceBucket(BaseModel):
    source: str
    readings: int
    init_ok: int
    init_error: int
    init_error_rate: float
    tools_ok: int
    tools_error: int
    tools_error_rate: float


class Totals(BaseModel):
    readings: int
    init_error: int
    init_error_rate: float


class HandshakeStatusErrorRateResponse(BaseModel):
    by_source: List[SourceBucket]
    totals: Totals
    generated_at: str


# --------------------------------------------------------------------------- computation


def _rate(errors: int, denominator: int) -> float:
    """Error rate over the assayed (non-NULL) population, 4 decimal places."""
    if denominator <= 0:
        return 0.0
    return round(float(errors) / float(denominator), 4)


def _ok_expr(column):
    return case((column == 0, 1), else_=0)


def _err_expr(column):
    return case((column.is_not(None) & (column != 0), 1), else_=0)


def compute_handshake_status_error_rates(db: Session) -> Dict[str, object]:
    """Per-source handshake init/tools status rates plus overall totals."""
    rows = db.execute(
        select(
            McpHandshakeReading.source,
            func.count(McpHandshakeReading.id),
            func.sum(_ok_expr(McpHandshakeReading.init_status)),
            func.sum(_err_expr(McpHandshakeReading.init_status)),
            func.sum(_ok_expr(McpHandshakeReading.tools_status)),
            func.sum(_err_expr(McpHandshakeReading.tools_status)),
        ).group_by(McpHandshakeReading.source)
    ).all()

    by_source: List[Dict[str, object]] = []
    total_readings = 0
    total_init_ok = 0
    total_init_error = 0

    for source, readings, init_ok, init_error, tools_ok, tools_error in rows:
        readings_i = int(readings or 0)
        init_ok_i = int(init_ok or 0)
        init_error_i = int(init_error or 0)
        tools_ok_i = int(tools_ok or 0)
        tools_error_i = int(tools_error or 0)
        total_readings += readings_i
        total_init_ok += init_ok_i
        total_init_error += init_error_i
        by_source.append(
            {
                "source": source or "unknown",
                "readings": readings_i,
                "init_ok": init_ok_i,
                "init_error": init_error_i,
                "init_error_rate": _rate(init_error_i, init_ok_i + init_error_i),
                "tools_ok": tools_ok_i,
                "tools_error": tools_error_i,
                "tools_error_rate": _rate(tools_error_i, tools_ok_i + tools_error_i),
            }
        )

    by_source.sort(key=lambda b: b["source"])

    return {
        "by_source": by_source,
        "totals": {
            "readings": total_readings,
            "init_error": total_init_error,
            "init_error_rate": _rate(total_init_error, total_init_ok + total_init_error),
        },
        "generated_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
    }


# --------------------------------------------------------------------------- router

router = APIRouter(prefix="/api")


@router.get(
    "/handshake/init-status-error-rate",
    response_model=HandshakeStatusErrorRateResponse,
)
def handshake_init_status_error_rate(
    db: Session = Depends(get_session),
) -> HandshakeStatusErrorRateResponse:
    """GET /api/handshake/init-status-error-rate"""
    return HandshakeStatusErrorRateResponse(**compute_handshake_status_error_rates(db))


# --------------------------------------------------------------------------- self-test


def _column_value(column):
    """Build a value matching the column's declared type."""
    if isinstance(column.type, DateTime):
        return datetime.now().replace(microsecond=0)
    return date.today()


def _seed(session) -> None:
    read_date = _column_value(McpHandshakeReading.__table__.c.read_date)
    observed_at = _column_value(McpHandshakeReading.__table__.c.observed_at)
    rows = [
        ("registry", 0, 0, "srv-registry-1"),
        ("registry", 0, 0, "srv-registry-2"),
        ("registry", 1, 1, "srv-registry-3"),
        ("manual", 1, 0, "srv-manual-1"),
    ]
    for source, init_status, tools_status, server_id in rows:
        session.add(
            McpHandshakeReading(
                server_id=server_id,
                read_date=read_date,
                observed_at=observed_at,
                server_name=server_id,
                server_version="1.0.0",
                protocol_version="2024-11-05",
                tool_count=3,
                source=source,
                init_status=init_status,
                tools_status=tools_status,
            )
        )
    session.commit()


def _main() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    _seed(session)

    test_app = FastAPI()
    test_app.include_router(router)

    def _override():
        yield session

    test_app.dependency_overrides[get_session] = _override

    client = TestClient(test_app)
    response = client.get("/api/handshake/init-status-error-rate")
    assert response.status_code == 200, response.text
    payload = response.json()

    buckets = {b["source"]: b for b in payload["by_source"]}
    registry = buckets["registry"]
    assert registry["readings"] == 3, registry
    assert registry["init_error"] == 1, registry
    assert abs(registry["init_error_rate"] - 0.3333) < 1e-4, registry
    assert buckets["manual"]["init_error_rate"] == 1.0, buckets["manual"]
    assert payload["totals"]["readings"] == 4, payload["totals"]
    assert "generated_at" in payload

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _main()