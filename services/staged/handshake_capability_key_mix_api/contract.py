from __future__ import annotations

import json
import sys
from datetime import date, datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    capabilities_column = McpHandshakeReading.__table__.c.capabilities
    read_date_column = McpHandshakeReading.__table__.c.read_date
    id_column = McpHandshakeReading.__table__.c.id

    try:
        capabilities_python_type = capabilities_column.type.python_type
    except NotImplementedError:
        capabilities_python_type = str

    try:
        read_date_python_type = read_date_column.type.python_type
    except NotImplementedError:
        read_date_python_type = str

    try:
        id_python_type = id_column.type.python_type
    except NotImplementedError:
        id_python_type = int

    def capabilities_value(payload: dict[str, object]) -> object:
        if capabilities_python_type in (dict, list):
            return payload
        return json.dumps(payload)

    if read_date_python_type is datetime:
        read_date_value: object = datetime(2025, 1, 1)
    elif read_date_python_type is date:
        read_date_value = date(2025, 1, 1)
    else:
        read_date_value = "2025-01-01"

    def id_value(index: int) -> object:
        if id_python_type is str:
            return f"handshake-{index}"
        return index

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            id=id_value(1),
            server_id="srv1",
            read_date=read_date_value,
            capabilities=capabilities_value(
                {"tools": ["search"], "resources": ["docs"]}
            ),
        )
    )
    s.add(
        McpHandshakeReading(
            id=id_value(2),
            server_id="srv2",
            read_date=read_date_value,
            capabilities=capabilities_value(
                {"tools": ["fetch"], "prompts": ["summarize"]}
            ),
        )
    )
    s.add(
        McpHandshakeReading(
            id=id_value(3),
            server_id="srv3",
            read_date=read_date_value,
            capabilities=capabilities_value({"tools": ["list"]}),
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/handshake/capability-key-mix")
    assert r.status_code == 200, r.text

    body = r.json()
    assert body["total_rows"] == 3, body

    by_key = {item["key"]: item for item in body["keys"]}
    assert "tools" in by_key, body
    assert by_key["tools"]["rows"] == 3, body
    assert by_key["tools"]["servers"] == 3, body
    assert "resources" in by_key, body
    assert by_key["resources"]["rows"] == 1, body
    assert by_key["resources"]["servers"] == 1, body

    row_counts = [item["rows"] for item in body["keys"]]
    assert row_counts == sorted(row_counts, reverse=True), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loud, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)