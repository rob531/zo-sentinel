"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import flag_mix

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class FlagMixEntry(BaseModel):
    unauth_access: str
    count: int
    distinct_servers: int


class FlagMixResponse(BaseModel):
    flags: list[FlagMixEntry]
    total_flags: int
    total_rows: int


@router.get("/flag-mix", response_model=FlagMixResponse)
def get_flag_mix(db: Session = Depends(get_session)) -> FlagMixResponse:
    return FlagMixResponse(**flag_mix(db))


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpUnauthAccess(
                server_id="server-1",
                url="https://one.example",
                unauth_access="open",
                source="test",
            ),
            McpUnauthAccess(
                server_id="server-2",
                url="https://two.example",
                unauth_access="open",
                source="test",
            ),
            McpUnauthAccess(
                server_id="server-3",
                url="https://three.example",
                unauth_access="closed",
                source="test",
            ),
        ]
    )
    testing_session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: testing_session

    response = TestClient(that_app).get("/api/unauth-access/flag-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3

    repeated = next(
        item for item in payload["flags"] if item["unauth_access"] == "open"
    )
    assert repeated["count"] == 2
    assert repeated["distinct_servers"] == 2
    assert all(item["unauth_access"] for item in payload["flags"])

    testing_session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()