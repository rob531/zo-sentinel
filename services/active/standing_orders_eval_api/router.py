from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

from .logic import get_standing_orders_eval

router = APIRouter(prefix="/api/standing-orders", tags=["standing-orders"])


@router.post("/evaluate")
def evaluate_standing_orders(
    rule_set: dict[str, Any] = Body(default_factory=dict),
    server_id: str | None = Query(default=None),
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        result = get_standing_orders_eval(
            session=session,
            server_id=server_id,
            read_date=read_date,
            rule_set=rule_set,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not isinstance(result, dict):
        raise HTTPException(status_code=500, detail="Invalid evaluation result")
    return result


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as session:
        session.add(
            McpToolListSnapshot(
                id=1,
                server_id="self-test-server",
                read_date="2026-12-17",
                tool_name="detailed_tool",
                title=None,
                description="A detailed tool",
                param_names=["value"],
                annotations={"hint": "present"},
                tool_sha256="detailed-sha",
                source="mcpsec_self_test",
            )
        )
        session.add(
            McpToolListSnapshot(
                id=2,
                server_id="self-test-server",
                read_date="2026-12-23",
                tool_name="names_only_tool",
                title=None,
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256="names-only-sha",
                source="a2ui_self_test",
            )
        )
        session.add(
            McpHandshakeReading(
                id=1,
                server_id="self-test-server",
                read_date="2026-12-23",
                init_status=200,
                tools_status=200,
                protocol_version=None,
                server_name=None,
                server_version=None,
                instructions=None,
                capabilities={},
                www_auth=None,
                tool_count=2,
                tools_sha256=None,
                source="mcpx_self_test",
            )
        )
        session.commit()

    app = FastAPI()
    app.include_router(router)

    def override_get_session():
        with testing_session() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        response = client.post(
            "/api/standing-orders/evaluate",
            params={"server_id": "missing-self-test-server"},
            json={"rule_set": {}},
        )
        assert response.status_code == 200, response.text
        assert "UNKNOWN" in response.text

    print("PASS")


if __name__ == "__main__":
    _self_test()