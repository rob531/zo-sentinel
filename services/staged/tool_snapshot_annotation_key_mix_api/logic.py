"""Logic for the tool snapshot annotation-key mix service."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _json_value(value: Any) -> Any:
    """Decode a JSON value when the database driver returns it as text."""
    if isinstance(value, (str, bytes, bytearray)):
        try:
            return json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
    return value


def _annotation_keys(value: Any) -> Iterable[str]:
    decoded = _json_value(value)
    if isinstance(decoded, dict):
        return decoded.keys()
    return ()


def _is_empty_annotations(value: Any) -> bool:
    decoded = _json_value(value)
    return decoded is None or decoded == {} or decoded == ""


def _has_empty_params(value: Any) -> bool:
    decoded = _json_value(value)
    return isinstance(decoded, list) and len(decoded) == 0


def annotation_key_mix(db: Session) -> Dict[str, Any]:
    """Compute annotation-key and snapshot-row counts from real snapshots."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.param_names,
        )
    ).all()

    key_rows: Dict[str, int] = {}
    key_servers: Dict[str, Set[Any]] = {}
    rows_without_annotations = 0
    rows_with_empty_params = 0

    for server_id, annotations, param_names in rows:
        if _is_empty_annotations(annotations):
            rows_without_annotations += 1
        else:
            for key in _annotation_keys(annotations):
                key_rows[key] = key_rows.get(key, 0) + 1
                key_servers.setdefault(key, set()).add(server_id)

        if _has_empty_params(param_names):
            rows_with_empty_params += 1

    annotation_keys = [
        {
            "key": key,
            "tool_rows": int(key_rows[key]),
            "distinct_servers": int(len(key_servers[key])),
        }
        for key in sorted(key_rows)
    ]

    return {
        "annotation_keys": annotation_keys,
        "rows_with_annotations": int(len(rows)) - rows_without_annotations,
        "rows_without_annotations": int(rows_without_annotations),
        "rows_with_empty_params": int(rows_with_empty_params),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


get_annotation_key_mix = annotation_key_mix
compute_annotation_key_mix = annotation_key_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    test_session = session_factory()

    test_session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                read_date=datetime.now(timezone.utc),
                tool_name="read_one",
                annotations={"readOnlyHint": True},
                param_names=[],
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-b",
                read_date=datetime.now(timezone.utc),
                tool_name="read_two",
                annotations={"readOnlyHint": False, "destructiveHint": True},
                param_names=["name"],
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-c",
                read_date=datetime.now(timezone.utc),
                tool_name="read_three",
                annotations=None,
                param_names=None,
            ),
        ]
    )
    test_session.commit()

    def override_session():
        yield test_session

    that_app = FastAPI()

    @that_app.get("/api/tool-snapshots/annotation-key-mix")
    def annotation_key_mix_endpoint(db: Session = Depends(get_session)):
        return annotation_key_mix(db)

    that_app.dependency_overrides[get_session] = override_session
    from fastapi.testclient import TestClient

    response = TestClient(that_app).get("/api/tool-snapshots/annotation-key-mix")
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["annotation_keys"]) == 2
    assert payload["rows_without_annotations"] == 1
    assert payload["rows_with_empty_params"] == 1
    print("PASS")