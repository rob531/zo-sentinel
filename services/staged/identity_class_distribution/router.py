"""HTTP surface for identity class distribution."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import identity_class_distribution

router = APIRouter(prefix="/api/identity", tags=["identity"])


class IdentityClassSummary(BaseModel):
    identity_class: str
    server_count: int
    distinct_identity_keys: int
    top_canonical_server_id: str | None


class IdentityClassDistributionResponse(BaseModel):
    total_servers: int
    classes: list[IdentityClassSummary]


def _build_response(payload: Any) -> IdentityClassDistributionResponse:
    if isinstance(payload, dict):
        raw_classes = payload.get("classes", [])
        total_servers = payload.get("total_servers")
    elif isinstance(payload, tuple) and len(payload) == 2:
        total_servers, raw_classes = payload
    else:
        raw_classes = payload
        total_servers = None

    if hasattr(payload, "classes") and not isinstance(payload, (dict, tuple, list)):
        raw_classes = payload.classes
        total_servers = getattr(payload, "total_servers", None)

    classes: list[IdentityClassSummary] = []
    for item in raw_classes or []:
        if isinstance(item, dict):
            values = item
        elif hasattr(item, "model_dump"):
            values = item.model_dump()
        elif hasattr(item, "_asdict"):
            values = item._asdict()
        else:
            values = {
                "identity_class": getattr(item, "identity_class"),
                "server_count": getattr(item, "server_count"),
                "distinct_identity_keys": getattr(item, "distinct_identity_keys"),
                "top_canonical_server_id": getattr(
                    item, "top_canonical_server_id", None
                ),
            }
        classes.append(
            IdentityClassSummary(
                identity_class=str(values["identity_class"]),
                server_count=int(values["server_count"]),
                distinct_identity_keys=int(values["distinct_identity_keys"]),
                top_canonical_server_id=(
                    str(values["top_canonical_server_id"])
                    if values.get("top_canonical_server_id") is not None
                    else None
                ),
            )
        )

    if total_servers is None:
        total_servers = sum(item.server_count for item in classes)

    return IdentityClassDistributionResponse(
        total_servers=int(total_servers),
        classes=classes,
    )


@router.get(
    "/classes",
    response_model=IdentityClassDistributionResponse,
)
def get_identity_classes(
    db: Session = Depends(get_session),
) -> IdentityClassDistributionResponse:
    return _build_response(identity_class_distribution(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ServerIdentity

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-1",
                    identity_key="shared-key",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="rule-a",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-2",
                    identity_key="shared-key",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="rule-b",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-3",
                    identity_key="beta-key",
                    identity_class="beta",
                    canonical_server_id="canonical-2",
                    rule="rule-c",
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="base-4",
                    identity_key="gamma-key",
                    identity_class="gamma",
                    canonical_server_id="canonical-3",
                    rule="rule-d",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/identity/classes")
        assert response.status_code == 200
        body = response.json()
        assert len(body["classes"]) >= 3
        alpha = next(
            item for item in body["classes"] if item["identity_class"] == "alpha"
        )
        assert alpha["server_count"] == 2
        assert alpha["distinct_identity_keys"] == 1

    print("PASS")