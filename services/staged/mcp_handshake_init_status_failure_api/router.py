"""router.py -- thin API surface for MCP handshake init‑status summary.

Exposes `router` (mounted under the service's prefix). Delegates to
`services.staged.mcp_handshake_init_status_failure_api.logic.compute_init_status_summary`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_init_status_summary

router = APIRouter(prefix="/api", tags=["handshake"])


class ByDateItem(BaseModel):
    date: str
    failed: int
    total: int


class InitStatusSummaryResponse(BaseModel):
    total: int
    init_ok: int
    init_failed: int
    tools_ok: int
    tools_failed: int
    failure_rate: float = Field(..., description="failed / total rounded to 4dp")
    by_date: list[ByDateItem]


@router.get(
    "/handshake/init-status-summary",
    response_model=InitStatusSummaryResponse,
    name="handshake_init_status_summary",
)
def get_init_status_summary(db: Session = Depends(get_session)) -> InitStatusSummaryResponse:
    """Return aggregated MCP handshake init‑status / tools‑status statistics."""
    summary = compute_init_status_summary(db)
    return InitStatusSummaryResponse(**summary)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base  # declarative base used by the real models
    from app.models import McpHandshakeReading

    # ------------------------------------------------------------------- #
    # Build an in‑memory SQLite DB mirroring the real schema
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSessionLocal = sessionmaker(bind=engine)

    def get_test_session() -> Session:  # pragma: no cover
        """Yield a fresh Session bound to the in‑memory DB."""
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------- #
    # Seed required rows
    # ------------------------------------------------------------------- #
    with TestSessionLocal() as db:
        rows = [
            McpHandshakeReading(
                id=1,
                read_date=datetime.date(2023, 1, 1),
                server_id=1,
                init_status=200,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=2,
                read_date=datetime.date(2023, 1, 1),
                server_id=2,
                init_status=500,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=3,
                read_date=datetime.date(2023, 1, 2),
                server_id=3,
                init_status=200,
                tools_status=404,
            ),
        ]
        db.add_all(rows)
        db.commit()

    # ------------------------------------------------------------------- #
    # Assemble FastAPI app with dependency override
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Perform request & validate contract
    # ------------------------------------------------------------------- #
    resp = client.get("/api/handshake/init-status-summary")
    assert resp.status_code == 200, f"unexpected status {resp.status_code}"
    data = resp.json()
    assert data["total"] == 3, "total count mismatch"
    assert data["init_failed"] == 1, "init_failed count mismatch"
    assert data["tools_failed"] == 1, "tools_failed count mismatch"
    assert isinstance(data["by_date"], list) and len(data["by_date"]) >= 1, "by_date missing"

    print("PASS")