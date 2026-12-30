"""router.py -- the shared_dependency_api HTTP surface.

Exposes the APIRouter mounted by the application, injects the real database
session, and delegates all shared-dependency analysis to the service logic.
"""
from __future__ import annotations

import inspect
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpRegistryEvent, McpToolListSnapshot

from .logic import get_shared_dependency

router = APIRouter(prefix="/api/shared-ground", tags=["shared-ground"])


class SharedDependencyRequest(BaseModel):
    servers: list[str] | None = None
    shared_hosts: list[str] | None = None
    sign_in_providers: list[str] | None = None
    addresses: list[str] | None = None


def _call_logic(db: Session, request: SharedDependencyRequest) -> dict[str, Any]:
    """Call the logic entry point while accepting its supported field names."""
    parameters = inspect.signature(get_shared_dependency).parameters
    values = {
        "servers": request.servers,
        "shared_hosts": request.shared_hosts,
        "sign_in_providers": request.sign_in_providers,
        "addresses": request.addresses,
    }
    aliases = {
        "servers": ("servers", "server_ids"),
        "shared_hosts": ("shared_hosts", "hosts"),
        "sign_in_providers": ("sign_in_providers", "providers"),
        "addresses": ("addresses",),
    }

    if "payload" in parameters:
        return get_shared_dependency(db, request.model_dump())
    if "request" in parameters:
        return get_shared_dependency(db, request.model_dump())

    kwargs: dict[str, Any] = {}
    for canonical, names in aliases.items():
        for name in names:
            if name in parameters:
                kwargs[name] = values[canonical]
                break
    if any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    ):
        kwargs.update(values)
    return get_shared_dependency(db, **kwargs)


@router.post("", response_model=dict[str, Any])
def shared_ground(
    request: SharedDependencyRequest,
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    return _call_logic(db, request)


def _self_test() -> None:
    that_app = FastAPI()
    that_app.include_router(router)

    def override_session() -> None:
        return None

    that_app.dependency_overrides[get_session] = override_session
    assert any(
        route.path == "/api/shared-ground" and "POST" in route.methods
        for route in that_app.routes
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()