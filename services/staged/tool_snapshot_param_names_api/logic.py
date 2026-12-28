"""Logic for tool snapshot parameter-name signature distributions."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


Signature = Tuple[str, ...]


def _normalise_param_names(value: Any) -> Signature | None:
    if value is None:
        return None

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    if not isinstance(value, (list, tuple)):
        return None

    try:
        return tuple(sorted(value))
    except (TypeError, ValueError):
        return None


def get_param_names_distribution(db: Session) -> Dict[str, Any]:
    """Return counts of tool rows and servers for each parameter-name set."""
    rows = db.execute(
        select(
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.server_id,
        )
    ).all()

    counts: Dict[Signature, int] = {}
    servers: Dict[Signature, set[Any]] = {}

    for param_names, server_id in rows:
        signature = _normalise_param_names(param_names)
        if signature is None:
            continue

        counts[signature] = counts.get(signature, 0) + 1
        servers.setdefault(signature, set()).add(server_id)

    signatures = [
        {
            "param_signature": list(signature),
            "tool_count": counts[signature],
            "server_count": len(servers[signature]),
        }
        for signature in counts
    ]
    signatures.sort(
        key=lambda item: (-item["tool_count"], tuple(item["param_signature"]))
    )

    return {
        "total_rows": len(rows),
        "distinct_signatures": signatures,
    }


def compute_param_names_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the distribution calculation."""
    return get_param_names_distribution(db)


def param_names_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the distribution calculation."""
    return get_param_names_distribution(db)


if __name__ == "__main__":
    from uuid import uuid4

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
    local_session = sessionmaker(bind=engine, expire_on_commit=False)

    def local_get_session():
        db = local_session()
        try:
            yield db
        finally:
            db.close()

    def _column_value(column: Any, integer_value: int, text_value: str) -> Any:
        try:
            python_type = column.type.python_type
        except (AttributeError, NotImplementedError):
            python_type = str
        if python_type is int:
            return integer_value
        if python_type is uuid4().__class__:
            return str(uuid4())
        return text_value

    id_column = McpToolListSnapshot.__table__.c.id
    server_id_column = McpToolListSnapshot.__table__.c.server_id

    db = local_session()
    db.add_all(
        [
            McpToolListSnapshot(
                id=_column_value(id_column, 1, "snapshot-1"),
                observed_at=datetime.now(timezone.utc),
                read_date=datetime.now(timezone.utc),
                server_id=_column_value(server_id_column, 1, "server-1"),
                tool_name="shared_tool",
                param_names=["b", "a"],
            ),
            McpToolListSnapshot(
                id=_column_value(id_column, 2, "snapshot-2"),
                observed_at=datetime.now(timezone.utc),
                read_date=datetime.now(timezone.utc),
                server_id=_column_value(server_id_column, 2, "server-2"),
                tool_name="shared_tool",
                param_names=["a", "b"],
            ),
            McpToolListSnapshot(
                id=_column_value(id_column, 3, "snapshot-3"),
                observed_at=datetime.now(timezone.utc),
                read_date=datetime.now(timezone.utc),
                server_id=_column_value(server_id_column, 3, "server-3"),
                tool_name="single_tool",
                param_names=["a"],
            ),
            McpToolListSnapshot(
                id=_column_value(id_column, 4, "snapshot-4"),
                observed_at=datetime.now(timezone.utc),
                read_date=datetime.now(timezone.utc),
                server_id=_column_value(server_id_column, 4, "server-4"),
                tool_name="null_tool",
                param_names=None,
            ),
        ]
    )
    db.commit()
    db.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = local_get_session

    @that_app.get("/api/tool-snapshot/param-names")
    def param_names_endpoint(db: Session = Depends(get_session)):
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            **get_param_names_distribution(db),
        }

    response = TestClient(that_app).get("/api/tool-snapshot/param-names")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    shared = next(
        item
        for item in payload["distinct_signatures"]
        if item["param_signature"] == ["a", "b"]
    )
    assert shared["tool_count"] == 2
    assert shared["server_count"] == 2
    assert all(
        item["param_signature"] != None
        for item in payload["distinct_signatures"]
    )
    print("PASS")