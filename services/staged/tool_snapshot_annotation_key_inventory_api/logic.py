"""Logic for the annotation-key inventory service."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import cast, create_engine, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_keys(value: Any) -> List[str]:
    if isinstance(value, str):
        import json

        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    if not isinstance(value, dict):
        return []
    return [str(key) for key in value.keys()]


def get_annotation_key_inventory(db: Session) -> Dict[str, Any]:
    """Return annotation-key counts and distinct server counts."""
    dialect_name = db.get_bind().dialect.name
    total_rows = int(
        db.execute(select(func.count()).select_from(McpToolListSnapshot)).scalar_one()
    )

    if dialect_name == "postgresql":
        annotations = func.coalesce(
            McpToolListSnapshot.annotations,
            cast({}, JSONB),
        )
        key_expression = func.jsonb_object_keys(annotations)
        rows = db.execute(
            select(
                key_expression.label("key"),
                func.count().label("row_count"),
                func.count(func.distinct(McpToolListSnapshot.server_id)).label(
                    "server_count"
                ),
            )
            .select_from(McpToolListSnapshot)
            .group_by(key_expression)
        ).all()
        keys = [
            {
                "key": str(key),
                "row_count": int(row_count),
                "server_count": int(server_count),
            }
            for key, row_count, server_count in rows
        ]
    else:
        source_rows = db.execute(
            select(
                McpToolListSnapshot.annotations,
                McpToolListSnapshot.server_id,
            )
        ).all()
        counts: Dict[str, Dict[str, Any]] = {}
        for annotations, server_id in source_rows:
            for key in _annotation_keys(annotations):
                item = counts.setdefault(
                    key,
                    {"row_count": 0, "servers": set()},
                )
                item["row_count"] += 1
                if server_id is not None:
                    item["servers"].add(server_id)
        keys = [
            {
                "key": key,
                "row_count": int(item["row_count"]),
                "server_count": len(item["servers"]),
            }
            for key, item in counts.items()
        ]

    keys.sort(key=lambda item: (-item["row_count"], item["key"]))
    return {"total_rows": total_rows, "keys": keys}


annotation_key_inventory = get_annotation_key_inventory


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = session_factory()
    try:
        for row_id, server_id in ((1, "server-a"), (2, "server-b"), (3, "server-a")):
            db.add(
                McpToolListSnapshot(
                    id=row_id,
                    annotations={
                        "readOnlyHint": True,
                        "destructiveHint": False,
                    },
                    description="fixture",
                    observed_at=datetime.now(timezone.utc),
                    param_names=[],
                    read_date=date.today(),
                    server_id=server_id,
                    source="self-test",
                    title="fixture tool",
                    tool_name=f"tool-{row_id}",
                    tool_sha256=f"sha-{row_id}",
                )
            )
        db.commit()
    finally:
        db.close()

    test_app = FastAPI()

    @test_app.get("/api/tools/annotation-keys")
    def annotation_keys(
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_annotation_key_inventory(session)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/tools/annotation-keys")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    by_key = {item["key"]: item for item in payload["keys"]}
    assert "readOnlyHint" in by_key
    assert "destructiveHint" in by_key
    assert by_key["readOnlyHint"]["row_count"] == 3
    assert by_key["destructiveHint"]["row_count"] == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()