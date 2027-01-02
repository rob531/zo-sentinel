"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def tool_sha256_reuse(db: Session) -> Dict[str, Any]:
    """Find tool hashes used by multiple distinct tool names."""
    rows = db.execute(
        select(
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.observed_at,
            McpToolListSnapshot.read_date,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for tool_sha256, tool_name, server_id, observed_at, read_date in rows:
        if not tool_sha256:
            continue

        entry = grouped.setdefault(
            tool_sha256,
            {
                "tool_names": set(),
                "server_ids": set(),
                "first_seen": None,
                "last_seen": None,
            },
        )
        if tool_name:
            entry["tool_names"].add(tool_name)
        if server_id:
            entry["server_ids"].add(server_id)

        seen_at = observed_at or read_date
        if seen_at is not None:
            if entry["first_seen"] is None or seen_at < entry["first_seen"]:
                entry["first_seen"] = seen_at
            if entry["last_seen"] is None or seen_at > entry["last_seen"]:
                entry["last_seen"] = seen_at

    reused_hashes: List[Dict[str, Any]] = []
    for tool_sha256, entry in grouped.items():
        tool_names = sorted(entry["tool_names"])
        if len(tool_names) < 2:
            continue
        reused_hashes.append(
            {
                "tool_sha256": tool_sha256,
                "tool_names": tool_names,
                "server_count": len(entry["server_ids"]),
                "first_seen": entry["first_seen"],
                "last_seen": entry["last_seen"],
            }
        )

    reused_hashes.sort(key=lambda row: row["tool_sha256"])
    return {
        "reused_hashes": reused_hashes,
        "total_hashes": len(grouped),
        "reuse_count": len(reused_hashes),
    }


def get_reuse_data(db: Session) -> Dict[str, Any]:
    """Return the tool-hash reuse report."""
    return tool_sha256_reuse(db)


def detect_sha256_reuse(db: Session) -> Dict[str, Any]:
    """Return the tool-hash reuse report."""
    return tool_sha256_reuse(db)


def get_sha256_reuse(db: Session) -> Dict[str, Any]:
    """Return the tool-hash reuse report."""
    return tool_sha256_reuse(db)


if __name__ == "__main__":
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
    McpToolListSnapshot.__table__.create(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    now = datetime.now(timezone.utc)
    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=1,
                    read_date=date.today(),
                    tool_name="search",
                    tool_sha256="hash-a",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=2,
                    read_date=date.today(),
                    tool_name="find",
                    tool_sha256="hash-a",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=1,
                    read_date=date.today(),
                    tool_name="lookup",
                    tool_sha256="hash-b",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=1,
                    read_date=date.today(),
                    tool_name="fetch",
                    tool_sha256="hash-c",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/security/tool-sha-reuse")
    def tool_sha_reuse_endpoint(session: Session = Depends(get_session)):
        return tool_sha256_reuse(session)

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/security/tool-sha-reuse")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["reuse_count"] == 1, payload
    assert payload["reused_hashes"][0]["tool_names"] == ["find", "search"], payload
    print("PASS")