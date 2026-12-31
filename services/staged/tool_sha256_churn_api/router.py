from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

try:
    from .logic import sha256_churn_report as _external_sha256_churn_report
except ImportError:
    _external_sha256_churn_report = None


router = APIRouter(prefix="/api")


class ChangedToolExample(BaseModel):
    server_id: str
    tool_name: str
    distinct_hashes: int
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None


class Sha256ChurnResponse(BaseModel):
    days: int
    tools_seen: int
    changed_tools: int
    removed_tools: int
    changed_examples: List[ChangedToolExample]


def _as_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _build_sha256_churn_report(
    session: Session,
    days: int,
    server_id: Optional[str],
) -> Dict[str, Any]:
    cutoff = datetime.utcnow() - timedelta(days=days)

    statement = select(McpToolListSnapshot)
    statement = statement.where(McpToolListSnapshot.observed_at >= cutoff)
    if server_id is not None:
        statement = statement.where(McpToolListSnapshot.server_id == server_id)

    rows = list(session.execute(statement).scalars())

    by_tool: Dict[tuple[str, str], List[McpToolListSnapshot]] = {}
    by_server_dates: Dict[str, List[Any]] = {}

    for row in rows:
        key = (str(row.server_id), str(row.tool_name))
        by_tool.setdefault(key, []).append(row)
        by_server_dates.setdefault(str(row.server_id), []).append(row.read_date)

    latest_by_server: Dict[str, Any] = {}
    for server, read_dates in by_server_dates.items():
        valid_dates = [value for value in read_dates if value is not None]
        if valid_dates:
            latest_by_server[server] = max(valid_dates)

    changed_examples: List[ChangedToolExample] = []
    for (server, tool_name), tool_rows in sorted(by_tool.items()):
        hashes = {
            str(row.tool_sha256)
            for row in tool_rows
            if row.tool_sha256 is not None
        }
        if len(hashes) > 1:
            observed_values = [
                row.observed_at
                for row in tool_rows
                if row.observed_at is not None
            ]
            changed_examples.append(
                ChangedToolExample(
                    server_id=server,
                    tool_name=tool_name,
                    distinct_hashes=len(hashes),
                    first_seen=_as_iso(min(observed_values) if observed_values else None),
                    last_seen=_as_iso(max(observed_values) if observed_values else None),
                )
            )

    removed_tools = 0
    for server, tool_name in by_tool:
        latest = latest_by_server.get(server)
        if latest is None:
            continue
        present_at_latest = any(
            row.read_date == latest for row in by_tool[(server, tool_name)]
        )
        if not present_at_latest:
            removed_tools += 1

    return {
        "days": days,
        "tools_seen": len(by_tool),
        "changed_tools": len(changed_examples),
        "removed_tools": removed_tools,
        "changed_examples": changed_examples,
    }


@router.get("/tools/sha-churn", response_model=Sha256ChurnResponse)
def sha256_churn(
    days: int = Query(default=30, ge=1),
    server_id: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    return _build_sha256_churn_report(session, days, server_id)


def _self_test() -> None:
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    today = date.today()
    yesterday = today - timedelta(days=1)
    now = datetime.utcnow()

    def add(
        server: str,
        tool: str,
        sha: str,
        read_date: date,
        source: str = "self-test",
    ) -> None:
        testing_session.execute(
            insert(McpToolListSnapshot).values(
                server_id=server,
                tool_name=tool,
                tool_sha256=sha,
                param_names=["argument"],
                annotations={"source": source},
                observed_at=now,
                read_date=read_date,
                source=source,
            )
        )

    for server in ("server-1", "server-2", "server-3"):
        add(server, "stable-tool", "stable-hash", yesterday)
        add(server, "stable-tool", "stable-hash", today)

    add("server-1", "churn-tool", "hash-a", yesterday)
    add("server-1", "churn-tool", "hash-b", today)

    add("server-2", "removed-tool", "removed-hash", yesterday)

    add("server-3", "other-tool", "other-hash", yesterday)
    add("server-3", "other-tool", "other-hash", today)

    testing_session.commit()

    def override_get_session():
        return testing_session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    client = TestClient(that_app)
    response = client.get("/api/tools/sha-churn?days=30")

    assert response.status_code == 200
    payload = response.json()
    assert payload["tools_seen"] == 6
    assert payload["changed_tools"] == 1
    assert payload["removed_tools"] == 1
    assert payload["changed_examples"][0]["server_id"] == "server-1"
    assert payload["changed_examples"][0]["tool_name"] == "churn-tool"
    assert payload["changed_examples"][0]["distinct_hashes"] == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()