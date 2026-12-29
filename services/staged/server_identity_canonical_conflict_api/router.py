"""HTTP surface for canonical server-identity conflict detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import canonical_conflict_report

router = APIRouter(prefix="/api", tags=["identity"])


class BaseKeyConflict(BaseModel):
    base_key: str
    canonical_server_ids: list[str]
    server_count: int


class AliasConflict(BaseModel):
    canonical_server_id: str
    server_ids: list[str]


class CanonicalConflictResponse(BaseModel):
    base_key_conflicts: list[BaseKeyConflict]
    alias_conflicts: list[AliasConflict]
    missing_canonical_count: int
    total_rows: int


@router.get(
    "/identity/canonical-conflicts",
    response_model=CanonicalConflictResponse,
)
def get_canonical_conflicts(
    db: Session = Depends(get_session),
) -> CanonicalConflictResponse:
    return CanonicalConflictResponse(**canonical_conflict_report(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ServerIdentity

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    ServerIdentity.__table__.create(bind=engine)
    with TestingSessionLocal() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="shared-base",
                    canonical_server_id="canonical-1",
                    identity_class="alias",
                    identity_key="identity-1",
                    rule="exact",
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="shared-base",
                    canonical_server_id="canonical-2",
                    identity_class="alias",
                    identity_key="identity-2",
                    rule="exact",
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="other-base",
                    canonical_server_id="canonical-1",
                    identity_class="alias",
                    identity_key="identity-3",
                    rule="exact",
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="missing-base",
                    canonical_server_id="",
                    identity_class="alias",
                    identity_key="identity-4",
                    rule="exact",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestingSessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/identity/canonical-conflicts")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["base_key_conflicts"]) == 1
    assert set(payload["base_key_conflicts"][0]["canonical_server_ids"]) == {
        "canonical-1",
        "canonical-2",
    }
    assert payload["missing_canonical_count"] == 1
    assert payload["total_rows"] == 4
    print("PASS")