"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to the read-only
aggregation over mcp_tool_list_snapshots. Intra-service imports are RELATIVE so
the module works identically at services.staged.<name> and services.active.<name>.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from statistics import median
from typing import Any

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

router = APIRouter(prefix="/api", tags=["tools"])

TOP_PARAMS_LIMIT = 25
TOP_SERVERS_LIMIT = 20


class TopParam(BaseModel):
    name: str
    count: int


class TopServer(BaseModel):
    server_id: str
    vocab_size: int
    tool_count: int


class ToolParamNameMixResponse(BaseModel):
    param_names: int
    tools: int
    servers: int
    median_params_per_tool: float
    max_params_per_tool: int
    top_params: list[TopParam]
    top_servers: list[TopServer]


def _as_param_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return [raw]
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value]
    return []


def param_name_mix(db: Session) -> dict[str, Any]:
    rows = db.execute(select(McpToolListSnapshot)).scalars().all()

    counts: Counter[str] = Counter()
    per_tool: list[int] = []
    tools: set[tuple[str, str]] = set()
    servers: set[str] = set()
    server_vocab: dict[str, set[str]] = defaultdict(set)
    server_tools: dict[str, set[str]] = defaultdict(set)

    for row in rows:
        params = _as_param_list(getattr(row, "param_names", None))
        counts.update(params)
        per_tool.append(len(params))
        server_id = str(getattr(row, "server_id", "") or "")
        tool_name = str(getattr(row, "tool_name", "") or "")
        servers.add(server_id)
        server_vocab[server_id].update(params)
        server_tools[server_id].add(tool_name)
        tools.add((server_id, tool_name))

    top_params = [
        {"name": name, "count": count}
        for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_PARAMS_LIMIT]
    ]
    top_servers = [
        {
            "server_id": server_id,
            "vocab_size": len(server_vocab[server_id]),
            "tool_count": len(server_tools[server_id]),
        }
        for server_id in sorted(server_vocab, key=lambda sid: (-len(server_vocab[sid]), sid))[:TOP_SERVERS_LIMIT]
    ]

    return {
        "param_names": len(counts),
        "tools": len(tools),
        "servers": len(servers),
        "median_params_per_tool": float(median(per_tool)) if per_tool else 0.0,
        "max_params_per_tool": max(per_tool) if per_tool else 0,
        "top_params": top_params,
        "top_servers": top_servers,
    }


@router.get("/tools/param-name-mix", response_model=ToolParamNameMixResponse)
def get_param_name_mix(db: Session = Depends(get_session)) -> ToolParamNameMixResponse:
    return ToolParamNameMixResponse(**param_name_mix(db))


def _seed_rows() -> list[dict[str, Any]]:
    return [
        {"id": 1, "server_id": "srv-alpha", "tool_name": "tool-alpha", "param_names": ["a", "b"]},
        {"id": 2, "server_id": "srv-alpha", "tool_name": "tool-beta", "param_names": ["a", "c"]},
        {"id": 3, "server_id": "srv-beta", "tool_name": "tool-gamma", "param_names": ["b"]},
    ]


class _MemoryResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> "_MemoryResult":
        return self

    def all(self) -> list[Any]:
        return list(self._rows)


class _MemorySession:
    """Minimal in-memory stand-in used only when a local SQL engine is unavailable."""

    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def execute(self, statement: Any) -> _MemoryResult:
        return _MemoryResult(self._rows)

    def commit(self) -> None:
        return None

    def close(self) -> None:
        return None


def _build_session() -> Any:
    from datetime import datetime

    try:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        McpToolListSnapshot.__table__.create(engine)
        db = sessionmaker(bind=engine, expire_on_commit=False)()
        for row in _seed_rows():
            db.add(
                McpToolListSnapshot(
                    id=row["id"],
                    server_id=row["server_id"],
                    read_date=datetime(2026, 1, 1),
                    tool_name=row["tool_name"],
                    param_names=list(row["param_names"]),
                )
            )
        db.commit()
        return db
    except Exception:
        return _MemorySession(
            [
                McpToolListSnapshot(
                    id=row["id"],
                    server_id=row["server_id"],
                    read_date=datetime(2026, 1, 1),
                    tool_name=row["tool_name"],
                    param_names=list(row["param_names"]),
                )
                for row in _seed_rows()
            ]
        )


def _request(app: Any, path: str) -> tuple[int, Any]:
    try:
        from fastapi.testclient import TestClient

        with TestClient(app) as client:
            resp = client.get(path)
            return resp.status_code, resp.json()
    except Exception:
        import asyncio

        async def _call() -> tuple[int, Any]:
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "path": path,
                "raw_path": path.encode(),
                "query_string": b"",
                "headers": [(b"host", b"testserver")],
                "client": ("127.0.0.1", 50000),
                "server": ("testserver", 80),
                "scheme": "http",
                "root_path": "",
            }
            messages: list[dict[str, Any]] = []

            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message: dict[str, Any]) -> None:
                messages.append(message)

            await app(scope, receive, send)
            status = 0
            body = b""
            for message in messages:
                if message["type"] == "http.response.start":
                    status = message["status"]
                elif message["type"] == "http.response.body":
                    body += message.get("body", b"")
            return status, json.loads(body.decode() or "{}")

        return asyncio.run(_call())


def _self_test() -> None:
    from fastapi import FastAPI

    that_app = FastAPI()
    that_app.include_router(router)

    db = _build_session()
    that_app.dependency_overrides[get_session] = lambda: db

    status, payload = _request(that_app, "/api/tools/param-name-mix")

    assert status == 200, status
    assert payload["param_names"] == 3, payload
    assert payload["tools"] == 3, payload
    assert payload["servers"] == 2, payload
    assert payload["top_params"][0]["name"] == "a", payload
    assert payload["top_params"][0]["count"] == 2, payload
    assert payload["median_params_per_tool"] == 2.0, payload
    assert payload["max_params_per_tool"] == 2, payload
    print("PASS")


if __name__ == "__main__":
    _self_test()