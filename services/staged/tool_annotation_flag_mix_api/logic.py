"""logic.py -- annotation flag mix computation over the real MCP snapshot data."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def flag_mix(db: Session) -> Dict[str, object]:
    """Return annotation-key counts and the number of annotated servers."""
    rows = db.execute(
        select(McpToolListSnapshot.server_id, McpToolListSnapshot.annotations)
    ).all()

    key_counts: Counter[str] = Counter()
    annotated_tool_rows = 0
    annotated_servers = set()

    for server_id, annotations in rows:
        if isinstance(annotations, str):
            try:
                annotations = json.loads(annotations)
            except (TypeError, ValueError):
                annotations = None

        if not isinstance(annotations, Mapping):
            continue

        keys = {str(key) for key in annotations.keys()}
        if not keys:
            continue

        annotated_tool_rows += 1
        annotated_servers.add(server_id)
        key_counts.update(keys)

    annotation_keys: List[Dict[str, object]] = [
        {"key": key, "count": count}
        for key, count in sorted(key_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "total_tool_rows": len(rows),
        "annotated_tool_rows": annotated_tool_rows,
        "servers_with_annotations": len(annotated_servers),
        "annotation_keys": annotation_keys,
    }


get_flag_mix = flag_mix


if __name__ == "__main__":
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
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    db = TestingSession()
    db.add_all(
        [
            McpToolListSnapshot(
                server_id="server-a",
                tool_name="read_file",
                annotations={"readOnlyHint": True},
                read_date=date.today(),
            ),
            McpToolListSnapshot(
                server_id="server-b",
                tool_name="write_file",
                annotations={"readOnlyHint": True, "destructiveHint": True},
                read_date=date.today(),
            ),
            McpToolListSnapshot(
                server_id="server-c",
                tool_name="plain_tool",
                annotations={},
                read_date=date.today(),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/annotations/flag-mix")
    def flag_mix_endpoint(session=Depends(get_session)):
        return flag_mix(session)

    response = TestClient(that_app).get("/api/tools/annotations/flag-mix")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_tool_rows"] == 3
    assert payload["annotated_tool_rows"] == 2
    assert payload["servers_with_annotations"] == 2
    assert next(item for item in payload["annotation_keys"] if item["key"] == "readOnlyHint")["count"] == 2
    assert next(item for item in payload["annotation_keys"] if item["key"] == "destructiveHint")["count"] == 1

    db.close()
    print("PASS")