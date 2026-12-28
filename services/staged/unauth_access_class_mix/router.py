"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpUnauthAccess

from .logic import unauth_access_class_mix

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class ClassInfo(BaseModel):
    unauth_access: str
    rows: int
    servers: int


class SourceInfo(BaseModel):
    source: str
    rows: int


class ClassMixResponse(BaseModel):
    classes: list[ClassInfo]
    sources: list[SourceInfo]
    flagged_servers: int
    stale_rows: int
    total_rows: int


@router.get("/class-mix", response_model=ClassMixResponse)
def get_class_mix(db: Session = Depends(get_session)) -> ClassMixResponse:
    """Return distribution of unauth_access classifications and related stats."""
    result = unauth_access_class_mix(db)
    return ClassMixResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Create an in‑memory SQLite DB that mimics the real schema
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    # Create tables
    Base.metadata.create_all(engine)

    # Dependency override
    def get_test_session() -> Session:  # pragma: no cover
        return SessionLocal()

    # Build a minimal FastAPI app for testing
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    # Seed test data (4 rows, 2 unauth_access values, 2 sources)
    now = datetime.utcnow()
    test_rows = [
        McpUnauthAccess(
            server_id=1,
            url="https://example.com/1",
            unauth_access="none",
            source="src1",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id=2,
            url="https://example.com/2",
            unauth_access="none",
            source="src2",
            updated_at=now - timedelta(days=10),  # stale
        ),
        McpUnauthAccess(
            server_id=3,
            url="https://example.com/3",
            unauth_access="full",
            source="src1",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id=4,
            url="https://example.com/4",
            unauth_access="full",
            source="src2",
            updated_at=now - timedelta(days=5),
        ),
    ]

    with SessionLocal() as sess:
        sess.add_all(test_rows)
        sess.commit()

    client = TestClient(app)

    response = client.get("/api/unauth-access/class-mix")
    assert response.status_code == 200, f"Unexpected status {response.status_code}"
    data = response.json()

    assert data["total_rows"] == 4, f"total_rows={data['total_rows']}"
    assert len(data["classes"]) == 2, f"classes count={len(data['classes'])}"
    assert data["sources"], "sources list is empty"

    print("PASS")