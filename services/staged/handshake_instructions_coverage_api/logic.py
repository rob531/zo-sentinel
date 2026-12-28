"""Logic for measuring MCP handshake instruction coverage."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, Iterator, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


__all__ = ["coverage_from_rows", "fetch_instructions_coverage"]


def _value(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    return getattr(row, name, None)


def _has_instructions(value: Any) -> bool:
    return value is not None and isinstance(value, str) and bool(value.strip())


def coverage_from_rows(rows: Iterable[Any]) -> Dict[str, Any]:
    """Compute handshake instruction coverage for already-fetched rows."""
    materialised = list(rows)
    readings = len(materialised)
    servers = {
        str(_value(row, "server_id"))
        for row in materialised
        if _value(row, "server_id") is not None
    }

    with_instructions = sum(
        1 for row in materialised if _has_instructions(_value(row, "instructions"))
    )
    without_instructions = readings - with_instructions

    top_without: list[Dict[str, Any]] = []
    seen_servers: set[str] = set()
    for row in materialised:
        if _has_instructions(_value(row, "instructions")):
            continue

        server_value = _value(row, "server_id")
        if server_value is None:
            continue
        server_id = str(server_value)
        if server_id in seen_servers:
            continue

        seen_servers.add(server_id)
        tool_count_value = _value(row, "tool_count")
        tool_count = int(tool_count_value) if tool_count_value is not None else None
        top_without.append({"server_id": server_id, "tool_count": tool_count})

        if len(top_without) >= 10:
            break

    return {
        "readings": readings,
        "servers_observed": len(servers),
        "with_instructions": with_instructions,
        "without_instructions": without_instructions,
        "coverage_ratio": (with_instructions / readings) if readings else 0.0,
        "top_without_instructions": top_without,
    }


@contextmanager
def _session_scope() -> Iterator[Session]:
    provider = get_session()
    if hasattr(provider, "__next__"):
        session = next(provider)
    else:
        session = provider
    try:
        yield session
    finally:
        close = getattr(provider, "close", None)
        if close is not None:
            close()
        elif session is not provider:
            session.close()


def fetch_instructions_coverage(
    days: int, db: Optional[Session] = None
) -> Dict[str, Any]:
    """Fetch handshake readings from the configured window and summarize them."""
    if isinstance(days, Session) and isinstance(db, int):
        days, db = db, days

    days = max(1, min(365, int(days)))
    cutoff = datetime.utcnow() - timedelta(days=days)

    def query(session: Session) -> Dict[str, Any]:
        rows = session.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.observed_at >= cutoff)
            .order_by(McpHandshakeReading.observed_at.desc())
        ).scalars().all()
        result = coverage_from_rows(rows)
        result["days"] = days
        return result

    if db is not None:
        return query(db)

    with _session_scope() as session:
        return query(session)


def _self_test() -> None:
    from datetime import date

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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session() -> Iterator[Session]:
        with TestingSession() as session:
            yield session

    with TestingSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="server-with-instructions",
                    instructions="Use the available tools.",
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    tool_count=4,
                ),
                McpHandshakeReading(
                    server_id="server-with-empty-instructions",
                    instructions="   ",
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    tool_count=2,
                ),
                McpHandshakeReading(
                    server_id="server-without-instructions",
                    instructions=None,
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    tool_count=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/instructions-coverage")
    def instructions_coverage(
        days: int = 30, session: Session = Depends(get_session)
    ) -> Dict[str, Any]:
        return fetch_instructions_coverage(days=days, db=session)

    response = TestClient(test_app).get(
        "/api/handshake/instructions-coverage", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["with_instructions"] == 1
    assert payload["without_instructions"] == 2
    assert payload["servers_observed"] == 3
    assert abs(payload["coverage_ratio"] - (1 / 3)) <= 1e-6
    print("PASS")


if __name__ == "__main__":
    _self_test()