"""HTTP surface for server-family analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_server_family

router = APIRouter(prefix="/api/families", tags=["families"])


@router.get("/{server_id}")
def get_family(server_id: str, db: Session = Depends(get_session)) -> dict:
    return get_server_family(db, server_id)


def _self_test() -> None:
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: None

    paths = {route.path for route in test_app.routes}
    assert "/api/families/{server_id}" in paths
    print("PASS")


if __name__ == "__main__":
    _self_test()