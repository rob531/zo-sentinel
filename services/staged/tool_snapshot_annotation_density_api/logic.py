"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real tool-list snapshot model through the application's SQLAlchemy
session. JSON text is parsed defensively before deciding whether a blob is
non-empty.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _parse_json(value: Any) -> Any:
    """Parse a JSON value, treating invalid or empty values as empty."""
    if value is None:
        return None
    if isinstance(value, (dict, list, str, int, float, bool)):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (TypeError, ValueError, json.JSONDecodeError):
                return None
        return value
    if isinstance(value, bytes):
        try:
            return json.loads(value.decode("utf-8"))
        except (UnicodeDecodeError, TypeError, ValueError, json.JSONDecodeError):
            return None
    return None


def _has_content(value: Any, *, list_only: bool = False) -> bool:
    parsed = _parse_json(value)
    if parsed is None:
        return False
    if list_only:
        return isinstance(parsed, list) and len(parsed) > 0
    if isinstance(parsed, (dict, list, str)):
        return len(parsed) > 0
    return True


def _description_length(value: Any) -> Optional[int]:
    if value is None:
        return None
    return len(str(value))


def _band(annotated: int, total: int) -> str:
    fraction = annotated / total if total else 0.0
    if fraction < 0.25:
        return "low"
    if fraction < 0.75:
        return "medium"
    return "high"


def annotation_density(db: Session) -> Dict[str, Any]:
    """Compute annotation density by server from real snapshot rows."""
    aggregate_rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            func.count().label("tool_count"),
            func.avg(
                func.length(McpToolListSnapshot.description)
            ).label("avg_description_chars"),
            func.sum(
                case(
                    (McpToolListSnapshot.param_names.is_not(None), 1),
                    else_=0,
                )
            ).label("raw_param_count"),
        )
        .group_by(McpToolListSnapshot.server_id)
    ).all()

    detail_rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.description,
        )
    ).all()

    details: Dict[str, List[Tuple[Any, Any, Any]]] = {}
    for server_id, annotations, param_names, description in detail_rows:
        details.setdefault(server_id, []).append(
            (annotations, param_names, description)
        )

    servers: List[Dict[str, Any]] = []
    for server_id, tool_count, avg_description_chars, _raw_param_count in aggregate_rows:
        rows = details.get(server_id, [])
        annotated_tools = sum(
            1 for annotations, _param_names, _description in rows
            if _has_content(annotations)
        )
        param_annotated_tools = sum(
            1 for _annotations, param_names, _description in rows
            if _has_content(param_names, list_only=True)
        )
        servers.append(
            {
                "server_id": server_id,
                "tool_count": int(tool_count),
                "annotated_tools": annotated_tools,
                "param_annotated_tools": param_annotated_tools,
                "avg_description_chars": float(avg_description_chars or 0.0),
                "density_band": _band(annotated_tools, int(tool_count)),
            }
        )

    servers.sort(key=lambda item: str(item["server_id"]))
    band_counts = {"low": 0, "medium": 0, "high": 0}
    for server in servers:
        band_counts[server["density_band"]] += 1

    return {
        "servers": servers,
        "totals": {
            "servers": len(servers),
            "tools": sum(server["tool_count"] for server in servers),
            "annotated_tools": sum(
                server["annotated_tools"] for server in servers
            ),
        },
        "bands": [
            {"band": band, "count": band_counts[band]}
            for band in ("low", "medium", "high")
        ],
    }


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    rows = [
        (
            1,
            "A",
            "tool-a-1",
            "First tool",
            "aaaa",
            json.dumps(["input"]),
            json.dumps({"input": {"type": "string"}}),
        ),
        (
            2,
            "A",
            "tool-a-2",
            "Second tool",
            "bbbb",
            json.dumps(["value"]),
            json.dumps({"value": {"type": "number"}}),
        ),
        (
            3,
            "A",
            "tool-a-3",
            "Third tool",
            "cccc",
            json.dumps(["flag"]),
            json.dumps({"flag": {"type": "boolean"}}),
        ),
        (
            4,
            "B",
            "tool-b-1",
            "Unannotated tool",
            "dddd",
            json.dumps([]),
            "",
        ),
    ]
    for row_id, server_id, tool_name, title, description, param_names, annotations in rows:
        testing_session.add(
            McpToolListSnapshot(
                id=row_id,
                server_id=server_id,
                read_date=datetime.now(timezone.utc),
                tool_name=tool_name,
                title=title,
                description=description,
                param_names=param_names,
                annotations=annotations,
                tool_sha256=f"sha-{row_id}",
                source="self-test",
                observed_at=datetime.now(timezone.utc),
            )
        )
    testing_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/annotation-density")
    def annotation_density_endpoint(db: Session = Depends(get_session)):
        return annotation_density(db)

    that_app.dependency_overrides[get_session] = lambda: testing_session
    with TestClient(that_app) as client:
        response = client.get("/api/tools/annotation-density")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["servers"] == 2
        assert payload["totals"]["tools"] == 4
        assert payload["totals"]["annotated_tools"] == 3
    print("PASS")