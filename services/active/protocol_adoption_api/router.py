from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

from .logic import protocol_adoption_by_date

router = APIRouter(prefix="/api/protocol-adoption", tags=["protocol-adoption"])


@router.get("")
def get_protocol_adoption(db: Session = Depends(get_session)) -> dict[str, Any]:
    return protocol_adoption_by_date(db)


def _self_test() -> None:
    from datetime import date

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    McpToolListSnapshot.__table__.create(test_engine)
    testing_session = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with testing_session() as db:
        db.add(
            McpHandshakeReading(
                server_id="self-test-server",
                read_date=date(2026, 12, 17),
                init_status="ok",
                tools_status="ok",
                protocol_version="2025-06-18",
                capabilities={"tools": {}},
                tool_count=1,
            )
        )
        db.add(
            McpToolListSnapshot(
                server_id="self-test-server",
                read_date=date(2026, 12, 17),
                tool_name="self_test_tool",
            )
        )
        db.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/protocol-adoption")
        assert response.status_code == 200, response.text

    print("PASS")


if __name__ == "__main__":
    _self_test()