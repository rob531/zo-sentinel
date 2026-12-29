"""Logic for the handshake instructions-length API."""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def get_handshake_instructions_length(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Return instruction-length bands and per-server instruction lengths."""
    instruction_length = func.length(
        func.coalesce(McpHandshakeReading.instructions, "")
    )
    is_empty = instruction_length == 0
    band = case(
        (is_empty, "empty"),
        (instruction_length < 200, "under_200"),
        (instruction_length <= 1000, "200_to_1000"),
        else_="over_1000",
    )

    server_rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            instruction_length.label("length"),
            band.label("band"),
        ).order_by(McpHandshakeReading.server_id)
    ).all()

    band_rows = db.execute(
        select(band.label("band"), func.count().label("count")).group_by(band)
    ).all()

    band_order = {
        "empty": 0,
        "under_200": 1,
        "200_to_1000": 2,
        "over_1000": 3,
    }
    bands = sorted(
        (
            {"band": str(row.band), "count": int(row.count)}
            for row in band_rows
        ),
        key=lambda item: band_order.get(str(item["band"]), len(band_order)),
    )
    servers = [
        {
            "server_id": str(row.server_id),
            "length": int(row.length),
            "band": str(row.band),
        }
        for row in server_rows
    ]

    return {"bands": bands, "servers": servers}


instructions_length = get_handshake_instructions_length


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="empty-server",
                    instructions="",
                    tool_count=0,
                    read_date=datetime(2024, 1, 1),
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="short-server",
                    instructions="short instructions",
                    tool_count=2,
                    read_date=datetime(2024, 1, 1),
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="long-server",
                    instructions="x" * 1001,
                    tool_count=3,
                    read_date=datetime(2024, 1, 1),
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/handshake/instructions-length")
    def handshake_instructions_length_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, List[Dict[str, object]]]:
        return get_handshake_instructions_length(db)

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/instructions-length")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["bands"]) == 3
        assert next(
            item for item in payload["bands"] if item["band"] == "empty"
        )["count"] == 1
        assert len(payload["servers"]) == 3

    print("PASS")