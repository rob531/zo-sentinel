"""Data and computation layer for handshake instruction-length bands."""

from __future__ import annotations

from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def instruction_length_bands(db: Session) -> Dict[str, object]:
    """Return instruction-length bands without exposing instruction text."""
    length_expression = func.length(
        func.coalesce(McpHandshakeReading.instructions, "")
    )
    rows = db.execute(
        select(
            length_expression,
            McpHandshakeReading.server_id,
            McpHandshakeReading.capabilities.is_not(None),
        )
    ).all()

    lengths = [int(row[0] or 0) for row in rows]
    total = len(lengths)
    counts = {
        "empty": 0,
        "1-500": 0,
        "501-2000": 0,
        "2001-10000": 0,
        "10000+": 0,
    }

    for length in lengths:
        if length == 0:
            counts["empty"] += 1
        elif length <= 500:
            counts["1-500"] += 1
        elif length <= 2000:
            counts["501-2000"] += 1
        elif length <= 10000:
            counts["2001-10000"] += 1
        else:
            counts["10000+"] += 1

    if lengths:
        ordered = sorted(lengths)
        middle = total // 2
        if total % 2:
            median_length = float(ordered[middle])
        else:
            median_length = (ordered[middle - 1] + ordered[middle]) / 2.0
        longest_row = max(rows, key=lambda row: int(row[0] or 0))
        longest = {
            "server_id": longest_row[1],
            "length": int(longest_row[0] or 0),
        }
    else:
        median_length = 0.0
        longest = {"server_id": None, "length": 0}

    return {
        "total": total,
        "bands": [{"band": band, "count": counts[band]} for band in counts],
        "longest": longest,
        "median_length": median_length,
        "with_capabilities": sum(1 for row in rows if bool(row[2])),
    }


def _self_test() -> None:
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=datetime(2024, 1, 1),
                    server_id="null-instructions",
                    instructions=None,
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=datetime(2024, 1, 1),
                    server_id="empty-instructions",
                    instructions="",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=datetime(2024, 1, 1),
                    server_id="short-instructions",
                    instructions="x" * 100,
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=datetime(2024, 1, 1),
                    server_id="long-instructions",
                    instructions="y" * 3000,
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/instruction-length-bands")
    def bands(db: Session = Depends(get_session)):
        return instruction_length_bands(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/instruction-length-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert sum(band["count"] for band in payload["bands"]) == 4
        empty = next(
            band for band in payload["bands"] if band["band"] == "empty"
        )
        assert empty["count"] == 2
        assert payload["longest"]["length"] == 3000

    print("PASS")


if __name__ == "__main__":
    _self_test()