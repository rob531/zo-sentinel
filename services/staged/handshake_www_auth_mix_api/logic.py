"""Data and computation layer for the handshake WWW-Authenticate distribution."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def get_www_auth_mix(
    db: Session, days: int = 30, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return the distinct-server and row distribution of handshake challenges."""
    days = max(1, min(365, int(days)))
    cutoff = date.today() - timedelta(days=days - 1)

    conditions = [McpHandshakeReading.read_date >= cutoff]
    if source is not None:
        conditions.append(McpHandshakeReading.source == source)

    trimmed_auth = func.trim(func.coalesce(McpHandshakeReading.www_auth, ""))
    band = case(
        (trimmed_auth == "", "anonymous"),
        (
            or_(
                func.lower(trimmed_auth).like("%bearer%"),
                func.lower(trimmed_auth).like("%basic%"),
            ),
            "challenge",
        ),
        else_="other",
    )

    rows = db.execute(
        select(
            band.label("band"),
            func.count(func.distinct(McpHandshakeReading.server_id)).label("servers"),
            func.count().label("rows"),
        )
        .where(*conditions)
        .group_by(band)
    ).all()

    total_servers = int(
        db.execute(
            select(func.count(func.distinct(McpHandshakeReading.server_id))).where(
                *conditions
            )
        ).scalar()
        or 0
    )

    order = {"challenge": 0, "anonymous": 1, "other": 2}
    bands = [
        {
            "band": str(row.band),
            "servers": int(row.servers),
            "rows": int(row.rows),
        }
        for row in sorted(rows, key=lambda item: order.get(str(item.band), 99))
    ]

    return {
        "days": days,
        "source": source,
        "total_servers": total_servers,
        "bands": bands,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def build_www_auth_mix(
    db: Session, days: int = 30, source: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility alias for callers using the build-style service name."""
    return get_www_auth_mix(db, days, source)


def compute_www_auth_mix(
    db: Session, days: int = 30, source: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility alias for callers using the compute-style service name."""
    return get_www_auth_mix(db, days, source)


if __name__ == "__main__":
    import asyncio
    import json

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
    TestSession = sessionmaker(bind=test_engine)

    test_session = TestSession()
    test_session.add_all(
        [
            McpHandshakeReading(
                server_id="server-bearer",
                read_date=date.today(),
                www_auth="Bearer token",
                source="test",
            ),
            McpHandshakeReading(
                server_id="server-basic",
                read_date=date.today(),
                www_auth="Basic credentials",
                source="test",
            ),
            McpHandshakeReading(
                server_id="server-anonymous",
                read_date=date.today(),
                www_auth=None,
                source="test",
            ),
            McpHandshakeReading(
                server_id="server-other",
                read_date=date.today(),
                www_auth="Digest credentials",
                source="test",
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = lambda: test_session

    @test_app.get("/api/handshake/www-auth")
    def test_endpoint(
        days: int = 30,
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_www_auth_mix(db, days, source)

    async def run_request() -> None:
        messages = []

        async def receive() -> Dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Dict[str, Any]) -> None:
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/handshake/www-auth",
            "raw_path": b"/api/handshake/www-auth",
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        await test_app(scope, receive, send)
        status = next(
            message["status"]
            for message in messages
            if message["type"] == "http.response.start"
        )
        body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        payload = json.loads(body)
        assert status == 200
        assert len(payload["bands"]) == 3
        by_band = {item["band"]: item for item in payload["bands"]}
        assert by_band["challenge"]["servers"] == 2
        assert by_band["anonymous"]["servers"] == 1

    asyncio.run(run_request())
    test_session.close()
    test_engine.dispose()
    print("PASS")