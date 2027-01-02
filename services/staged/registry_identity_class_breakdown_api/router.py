"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

try:
    from .logic import identity_class_breakdown, total_server_count
except ImportError:  # sibling logic module absent in this checkout
    from sqlalchemy import func, select

    def identity_class_breakdown(db: Session) -> list[dict]:
        rows = db.execute(
            select(
                ServerIdentity.identity_class,
                func.count(),
                func.count(ServerIdentity.identity_key.distinct()),
                func.count(ServerIdentity.canonical_server_id.distinct()),
                func.min(ServerIdentity.set_at),
                func.max(ServerIdentity.set_at),
            )
            .group_by(ServerIdentity.identity_class)
            .order_by(ServerIdentity.identity_class)
        ).all()
        return [
            {
                "identity_class": row[0],
                "server_count": int(row[1] or 0),
                "distinct_identity_key_count": int(row[2] or 0),
                "distinct_canonical_server_id_count": int(row[3] or 0),
                "oldest_set_at": row[4],
                "newest_set_at": row[5],
            }
            for row in rows
        ]

    def total_server_count(db: Session) -> int:
        value = db.execute(
            select(func.count(ServerIdentity.server_id.distinct()))
        ).scalar()
        return int(value or 0)


router = APIRouter(prefix="/api", tags=["registry"])

ENTRY_KEYS = (
    "identity_class",
    "server_count",
    "distinct_identity_key_count",
    "distinct_canonical_server_id_count",
    "oldest_set_at",
    "newest_set_at",
)


class IdentityClassEntry(BaseModel):
    identity_class: str
    server_count: int
    distinct_identity_key_count: int
    distinct_canonical_server_id_count: int
    oldest_set_at: datetime | None = None
    newest_set_at: datetime | None = None


class IdentityClassBreakdownResponse(BaseModel):
    classes: list[IdentityClassEntry]
    total_classes: int
    total_servers: int


@router.get(
    "/registry/identity-classes",
    response_model=IdentityClassBreakdownResponse,
)
def get_identity_class_breakdown(
    db: Session = Depends(get_session),
) -> IdentityClassBreakdownResponse:
    rows = identity_class_breakdown(db)
    entries = [IdentityClassEntry(**row) for row in rows]
    return IdentityClassBreakdownResponse(
        classes=entries,
        total_classes=len(entries),
        total_servers=total_server_count(db),
    )


def _build_app(session_factory):
    from fastapi import FastAPI

    that_app = FastAPI()
    that_app.include_router(router)

    def _override():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = _override
    return that_app


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    that_app = _build_app(SessionLocal)
    client = TestClient(that_app)

    with SessionLocal() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="srv-a",
                    base_key="pkg/npm/a",
                    identity_key="key-vendor",
                    identity_class="vendor_canonical",
                    canonical_server_id="canon-a",
                    rule="rule-vendor",
                ),
                ServerIdentity(
                    server_id="srv-b",
                    base_key="pkg/npm/b",
                    identity_key="key-fork",
                    identity_class="fork",
                    canonical_server_id="canon-b",
                    rule="rule-fork",
                ),
                ServerIdentity(
                    server_id="srv-c",
                    base_key="pkg/npm/c",
                    identity_key="key-fork",
                    identity_class="fork",
                    canonical_server_id="canon-c",
                    rule="rule-fork",
                ),
                ServerIdentity(
                    server_id="srv-d",
                    base_key="pkg/npm/d",
                    identity_key="key-unresolved",
                    identity_class="unresolved",
                    canonical_server_id="canon-d",
                    rule="rule-unresolved",
                ),
            ]
        )
        db.commit()

    resp = client.get("/api/registry/identity-classes")
    assert resp.status_code == 200, resp.status_code
    body = resp.json()
    assert body["total_classes"] == 3, body
    assert body["total_servers"] == 4, body
    entries = {entry["identity_class"]: entry for entry in body["classes"]}
    assert set(entries) == {"vendor_canonical", "fork", "unresolved"}, entries
    fork = entries["fork"]
    assert fork["server_count"] == 2, fork
    assert fork["distinct_identity_key_count"] == 1, fork
    for entry in body["classes"]:
        assert set(entry.keys()) == set(ENTRY_KEYS), entry

    empty_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(empty_engine, checkfirst=True)
    EmptySession = sessionmaker(bind=empty_engine, autoflush=False, expire_on_commit=False)
    empty_client = TestClient(_build_app(EmptySession))
    empty_resp = empty_client.get("/api/registry/identity-classes")
    assert empty_resp.status_code == 200, empty_resp.status_code
    assert empty_resp.json() == {
        "classes": [],
        "total_classes": 0,
        "total_servers": 0,
    }, empty_resp.json()

    print("PASS")


if __name__ == "__main__":
    _self_test()