"""Data and computation for the handshake instructions presence API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import fmean, median
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _instructions_length(instructions: Any) -> int | None:
    if not isinstance(instructions, str) or not instructions.strip():
        return None
    return len(instructions)


def _pct(numerator: int, denominator: int) -> float:
    return float(numerator / denominator * 100.0) if denominator else 0.0


def instructions_presence_metrics(db: Session, days: int) -> Dict[str, Any]:
    """Calculate instruction presence metrics from recent handshake readings."""
    if days < 1:
        raise ValueError("days must be at least 1")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    readings = list(
        db.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.observed_at >= cutoff)
            .order_by(McpHandshakeReading.observed_at)
        ).scalars()
    )

    server_stats: Dict[str, Dict[str, Any]] = {}
    protocol_stats: Dict[str, Dict[str, int]] = {}
    server_name_stats: Dict[bool, Dict[str, int]] = {
        True: {"count": 0, "with_instructions": 0},
        False: {"count": 0, "with_instructions": 0},
    }
    instruction_lengths: list[int] = []

    for reading in readings:
        server_id = str(reading.server_id)
        length = _instructions_length(reading.instructions)
        has_instructions = length is not None

        server = server_stats.setdefault(
            server_id,
            {
                "server_id": server_id,
                "server_name": None,
                "handshakes": 0,
                "handshakes_with_instructions": 0,
                "instruction_lengths": [],
            },
        )
        server["handshakes"] += 1
        if has_instructions:
            server["handshakes_with_instructions"] += 1
            server["instruction_lengths"].append(length)
            instruction_lengths.append(length)
        if reading.server_name and reading.server_name.strip():
            server["server_name"] = reading.server_name

        protocol_version = reading.protocol_version or "unknown"
        protocol = protocol_stats.setdefault(
            protocol_version,
            {"count": 0, "with_instructions": 0},
        )
        protocol["count"] += 1
        if has_instructions:
            protocol["with_instructions"] += 1

        server_name_present = bool(
            isinstance(reading.server_name, str) and reading.server_name.strip()
        )
        name_group = server_name_stats[server_name_present]
        name_group["count"] += 1
        if has_instructions:
            name_group["with_instructions"] += 1

    by_server: list[Dict[str, Any]] = []
    servers_with_instructions = 0

    for server_id in sorted(server_stats):
        server = server_stats[server_id]
        lengths = server.pop("instruction_lengths")
        server_with_instructions = server["handshakes_with_instructions"] > 0
        if server_with_instructions:
            servers_with_instructions += 1
        server["with_instructions"] = server_with_instructions
        server["without_instructions"] = not server_with_instructions
        server["presence_pct"] = _pct(
            server["handshakes_with_instructions"], server["handshakes"]
        )
        server["median_instructions_len"] = (
            float(median(lengths)) if lengths else 0.0
        )
        server["mean_instructions_len"] = fmean(lengths) if lengths else 0.0
        by_server.append(server)

    servers_seen = len(server_stats)
    servers_without_instructions = servers_seen - servers_with_instructions

    by_protocol_version = []
    for protocol_version in sorted(protocol_stats):
        stats = protocol_stats[protocol_version]
        by_protocol_version.append(
            {
                "protocol_version": protocol_version,
                "count": stats["count"],
                "with_instructions": stats["with_instructions"],
                "presence_pct": _pct(
                    stats["with_instructions"], stats["count"]
                ),
            }
        )

    by_server_name_presence = []
    for present in (True, False):
        stats = server_name_stats[present]
        by_server_name_presence.append(
            {
                "server_name_present": present,
                "count": stats["count"],
                "with_instructions": stats["with_instructions"],
                "presence_pct": _pct(
                    stats["with_instructions"], stats["count"]
                ),
            }
        )

    return {
        "days": days,
        "servers_seen": servers_seen,
        "with_instructions": servers_with_instructions,
        "without_instructions": servers_without_instructions,
        "presence_pct": _pct(servers_with_instructions, servers_seen),
        "median_instructions_len": (
            float(median(instruction_lengths)) if instruction_lengths else 0.0
        ),
        "mean_instructions_len": (
            fmean(instruction_lengths) if instruction_lengths else 0.0
        ),
        "handshakes_seen": len(readings),
        "handshakes_with_instructions": len(instruction_lengths),
        "by_protocol_version": by_protocol_version,
        "by_server_name_presence": by_server_name_presence,
        "by_server": by_server,
    }


compute_presence_metrics = instructions_presence_metrics
get_presence_metrics = instructions_presence_metrics
get_instructions_presence = instructions_presence_metrics
get_handshake_presence = instructions_presence_metrics


if __name__ == "__main__":
    from datetime import date

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    now = datetime.now(timezone.utc)
    test_db.add_all(
        [
            McpHandshakeReading(
                server_id="server-empty",
                observed_at=now,
                read_date=date.today(),
                instructions="",
                protocol_version="2024-11-05",
                server_name="Empty Instructions",
                server_version="1.0.0",
                init_status="ok",
                tools_status="ok",
                tool_count=2,
            ),
            McpHandshakeReading(
                server_id="server-long",
                observed_at=now,
                read_date=date.today(),
                instructions="x" * 12,
                protocol_version="2024-11-05",
                server_name="Long Instructions",
                server_version="1.0.0",
                init_status="ok",
                tools_status="ok",
                tool_count=3,
            ),
            McpHandshakeReading(
                server_id="server-missing",
                observed_at=now,
                read_date=date.today(),
                instructions=None,
                protocol_version="2025-03-26",
                server_name="Missing Instructions",
                server_version="1.0.0",
                init_status="ok",
                tools_status="ok",
                tool_count=1,
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/handshake/instructions-presence")
    def instructions_presence_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return instructions_presence_metrics(db, days)

    test_app.dependency_overrides[get_session] = lambda: test_db

    with TestClient(test_app) as client:
        response = client.get(
            "/api/handshake/instructions-presence", params={"days": 30}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["servers_seen"] == 3
        assert payload["with_instructions"] == 1
        assert payload["without_instructions"] == 2
        assert payload["median_instructions_len"] == 12

    test_db.close()
    test_engine.dispose()
    print("PASS")