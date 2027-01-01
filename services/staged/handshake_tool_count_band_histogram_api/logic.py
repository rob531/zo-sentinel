"""logic.py -- handshake tool-count band computation over the real app models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Iterable, Mapping, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


BAND_ORDER = ("0", "1-5", "6-20", "21-50", "51+", "unknown")


def band_for_tool_count(tool_count: Any) -> str:
    """Return the fixed capability-breadth band for a tool count."""
    if tool_count is None:
        return "unknown"
    try:
        count = int(tool_count)
    except (TypeError, ValueError):
        return "unknown"
    if count <= 0:
        return "0"
    if count <= 5:
        return "1-5"
    if count <= 20:
        return "6-20"
    if count <= 50:
        return "21-50"
    return "51+"


def _row_value(row: Any, name: str, index: int) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    value = getattr(row, name, None)
    if value is not None:
        return value
    try:
        return row[index]
    except (IndexError, KeyError, TypeError):
        return None


def _last_seen_value(current: Any, candidate: Any) -> Any:
    """Choose the later observed_at value while accepting ORM and ISO values."""
    if candidate is None:
        return current
    if current is None:
        return candidate
    try:
        current_key = _observed_at_key(current)
        candidate_key = _observed_at_key(candidate)
        if candidate_key >= current_key:
            return candidate
    except (TypeError, ValueError, AttributeError):
        pass
    return current


def _observed_at_key(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).timestamp()
    return str(value)


def _last_seen_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def tool_count_bands(rows: Iterable[Any]) -> Dict[str, Any]:
    """Compute tool-count bands from handshake-reading rows.

    Rows may be ORM objects, mappings, or three-tuples ordered as
    ``(tool_count, server_id, observed_at)``.
    """
    bands: Dict[str, Dict[str, Any]] = {
        band: {
            "band": band,
            "readings": 0,
            "servers": 0,
            "last_seen": None,
            "_server_ids": set(),
        }
        for band in BAND_ORDER
    }
    all_server_ids = set()
    total_readings = 0

    for row in rows:
        total_readings += 1
        tool_count = _row_value(row, "tool_count", 0)
        server_id = _row_value(row, "server_id", 1)
        observed_at = _row_value(row, "observed_at", 2)
        band = bands[band_for_tool_count(tool_count)]
        band["readings"] += 1

        if server_id is not None:
            try:
                band["_server_ids"].add(server_id)
                all_server_ids.add(server_id)
            except TypeError:
                marker = repr(server_id)
                band["_server_ids"].add(marker)
                all_server_ids.add(marker)

        band["last_seen"] = _last_seen_value(band["last_seen"], observed_at)

    output_bands = []
    for band_name in BAND_ORDER:
        band = bands[band_name]
        output_bands.append(
            {
                "band": band_name,
                "readings": int(band["readings"]),
                "servers": len(band["_server_ids"]),
                "last_seen": _last_seen_text(band["last_seen"]),
            }
        )

    return {
        "bands": output_bands,
        "total_readings": int(total_readings),
        "total_servers": len(all_server_ids),
    }


def query_tool_count_bands(db: Session) -> Dict[str, Any]:
    """Read handshake readings from the real app model and compute bands."""
    rows = db.execute(
        select(
            McpHandshakeReading.tool_count,
            McpHandshakeReading.server_id,
            McpHandshakeReading.observed_at,
        )
    ).all()
    return tool_count_bands(rows)


def tool_count_bands_endpoint(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """FastAPI-compatible data-layer entry point."""
    return query_tool_count_bands(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(that_engine)
    ThatSession = sessionmaker(bind=that_engine)
    that_db = ThatSession()

    now = datetime(2024, 1, 1, 12, 0, 0)
    seeded = [
        (1, "server-1", 0),
        (2, "server-2", 3),
        (3, "server-3", 12),
        (4, "server-4", 40),
        (5, "server-5", 90),
        (6, "server-6", None),
        (7, "server-7", 0),
        (8, "server-8", 12),
    ]
    for row_id, server_id, tool_count in seeded:
        that_db.add(
            McpHandshakeReading(
                id=row_id,
                read_date=now,
                server_id=server_id,
                tool_count=tool_count,
                observed_at=now,
                init_status="ok",
                source="self-test",
            )
        )
    that_db.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = lambda: that_db

    @that_app.get("/api/handshake/tool-count-bands")
    def read_bands(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return query_tool_count_bands(db)

    response = TestClient(that_app).get("/api/handshake/tool-count-bands")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"bands", "total_readings", "total_servers"}
    assert payload["total_readings"] == 8
    assert [band["band"] for band in payload["bands"]] == list(BAND_ORDER)
    assert next(band for band in payload["bands"] if band["band"] == "1-5")["readings"] == 1
    assert next(band for band in payload["bands"] if band["band"] == "unknown")["readings"] == 1
    print("PASS")