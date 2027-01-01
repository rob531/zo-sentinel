"""Read-only computation over MCP tool-list snapshots."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from statistics import median
from typing import Dict, List, Tuple

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


class ParamNameMixResponse(BaseModel):
    param_names: int
    tools: int
    servers: int
    median_params_per_tool: float
    max_params_per_tool: int
    top_params: List[Dict[str, object]]
    top_servers: List[Dict[str, object]]


router = APIRouter(prefix="/api")


def _param_name_list(value: object) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(item) for item in value if item is not None]


def compute_param_name_mix(db: Session) -> ParamNameMixResponse:
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.param_names,
        )
    ).all()

    param_counts: Counter[str] = Counter()
    per_server_params: Dict[str, set[str]] = defaultdict(set)
    per_server_tools: Dict[str, set[Tuple[str, str]]] = defaultdict(set)
    param_counts_per_row: List[int] = []
    tools: set[Tuple[str, str]] = set()

    for server_id, tool_name, raw_param_names in rows:
        server = str(server_id or "")
        tool = str(tool_name or "")
        names = _param_name_list(raw_param_names)
        param_counts_per_row.append(len(names))
        tools.add((server, tool))
        per_server_tools[server].add((server, tool))
        for name in names:
            param_counts[name] += 1
            per_server_params[server].add(name)

    top_params = [
        {"name": name, "count": int(count)}
        for name, count in sorted(param_counts.items(), key=lambda item: (-item[1], item[0]))[:25]
    ]
    top_servers = [
        {
            "server_id": server_id,
            "vocab_size": len(per_server_params.get(server_id, set())),
            "tool_count": len(per_server_tools.get(server_id, set())),
        }
        for server_id in sorted(per_server_params)
    ]
    top_servers.sort(key=lambda item: (-int(item["vocab_size"]), str(item["server_id"])))
    top_servers = top_servers[:20]

    return ParamNameMixResponse(
        param_names=len(param_counts),
        tools=len(tools),
        servers=len(per_server_params),
        median_params_per_tool=float(median(param_counts_per_row)) if param_counts_per_row else 0.0,
        max_params_per_tool=max(param_counts_per_row) if param_counts_per_row else 0,
        top_params=top_params,
        top_servers=top_servers,
    )


@router.get(
    "/tools/param-name-mix",
    response_model=ParamNameMixResponse,
)
def get_param_name_mix(db: Session = Depends(get_session)) -> ParamNameMixResponse:
    return compute_param_name_mix(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                read_date="2026-01-01",
                tool_name="tool-one",
                param_names=["a", "b"],
                source="self-test",
            )
        )
        session.add(
            McpToolListSnapshot(
                id=2,
                server_id="server-a",
                read_date="2026-01-01",
                tool_name="tool-two",
                param_names=["a", "c"],
                source="self-test",
            )
        )
        session.add(
            McpToolListSnapshot(
                id=3,
                server_id="server-b",
                read_date="2026-01-01",
                tool_name="tool-three",
                param_names=["b"],
                source="self-test",
            )
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/tools/param-name-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["param_names"] == 3
    assert payload["tools"] == 3
    assert payload["top_params"][0]["name"] == "a"
    assert payload["top_params"][0]["count"] == 2
    assert payload["median_params_per_tool"] == 2.0
    print("PASS")