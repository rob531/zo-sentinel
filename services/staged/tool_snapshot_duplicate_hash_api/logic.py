"""Logic for identifying tool snapshot hashes shared by multiple server/tool pairs."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def duplicate_hash_summary(db: Session) -> Dict[str, object]:
    """Return hashes shared by more than one distinct server/tool pair."""
    rows = db.execute(
        select(
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
        ).where(McpToolListSnapshot.tool_sha256.is_not(None))
    ).all()

    grouped: Dict[str, set[tuple[str, str]]] = {}
    for tool_sha256, server_id, tool_name in rows:
        grouped.setdefault(tool_sha256, set()).add((server_id, tool_name))

    duplicate_hashes: List[Dict[str, object]] = []
    for tool_sha256, pairs in grouped.items():
        if len(pairs) <= 1:
            continue

        servers = sorted({server_id for server_id, _ in pairs})
        tools = sorted({tool_name for _, tool_name in pairs})
        duplicate_hashes.append(
            {
                "tool_sha256": tool_sha256,
                "occurrences": len(pairs),
                "servers": servers,
                "tools": tools,
            }
        )

    duplicate_hashes.sort(
        key=lambda item: (-int(item["occurrences"]), str(item["tool_sha256"]))
    )
    duplicate_hashes = duplicate_hashes[:100]

    return {
        "duplicate_count": len(duplicate_hashes),
        "duplicate_hashes": duplicate_hashes,
    }


def get_duplicate_hashes(db: Session) -> Dict[str, object]:
    """Compatibility name for callers of the duplicate-hash computation."""
    return duplicate_hash_summary(db)


class DuplicateHashEntry(BaseModel):
    tool_sha256: str
    occurrences: int
    servers: List[str]
    tools: List[str]


class DuplicateHashResponse(BaseModel):
    duplicate_count: int
    duplicate_hashes: List[DuplicateHashEntry]


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        read_date = datetime.now(timezone.utc)
        db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="tool-a",
                    read_date=read_date,
                    tool_sha256="hash-duplicate",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    tool_name="tool-b",
                    read_date=read_date,
                    tool_sha256="hash-duplicate",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-c",
                    tool_name="tool-c",
                    read_date=read_date,
                    tool_sha256="hash-unique-c",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-d",
                    tool_name="tool-d",
                    read_date=read_date,
                    tool_sha256="hash-unique-d",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get(
        "/api/tools/duplicate-hash",
        response_model=DuplicateHashResponse,
    )
    def duplicate_hash_endpoint(db: Session = Depends(get_session)):
        return duplicate_hash_summary(db)

    with TestClient(that_app) as client:
        response = client.get("/api/tools/duplicate-hash")
        assert response.status_code == 200
        payload = response.json()
        assert payload["duplicate_count"] == 1
        assert payload["duplicate_hashes"][0]["occurrences"] == 2

    print("PASS")


if __name__ == "__main__":
    _run_self_test()