"""Logic for MCP registry confidence-band aggregation."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


CONFIDENCE_BANDS = (
    ("[0,0.2)", 0.2),
    ("[0.2,0.4)", 0.4),
    ("[0.4,0.6)", 0.6),
    ("[0.6,0.8)", 0.8),
    ("[0.8,1.0]", None),
)


def confidence_bands(db: Session) -> Dict[str, object]:
    """Return confidence-band counts for the real MCP server registry."""
    bucket = case(
        *[
            (McpServerRegistry.confidence < upper, label)
            for label, upper in CONFIDENCE_BANDS[:-1]
        ],
        else_=CONFIDENCE_BANDS[-1][0],
    )

    rows = db.execute(
        select(bucket, func.count())
        .where(McpServerRegistry.confidence.is_not(None))
        .group_by(bucket)
    ).all()

    counts = {label: 0 for label, _ in CONFIDENCE_BANDS}
    for label, count in rows:
        if label in counts:
            counts[label] = int(count)

    scored = sum(counts.values())
    total = int(
        db.execute(select(func.count()).select_from(McpServerRegistry)).scalar_one()
    )

    bands: List[Dict[str, object]] = [
        {"band": label, "count": counts[label]} for label, _ in CONFIDENCE_BANDS
    ]

    return {
        "total": total,
        "scored": scored,
        "null_count": total - scored,
        "bands": bands,
    }


def get_confidence_bands(db: Session) -> Dict[str, object]:
    """Compatibility name for routers importing a get-style computation."""
    return confidence_bands(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="confidence-1", confidence=0.1),
                McpServerRegistry(server_id="confidence-2", confidence=0.5),
                McpServerRegistry(server_id="confidence-3", confidence=0.9),
                McpServerRegistry(server_id="confidence-4", confidence=None),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/registry/confidence-bands")
    def read_confidence_bands(db: Session = Depends(get_session)):
        return confidence_bands(db)

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/confidence-bands")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["scored"] == 3
        assert payload["null_count"] == 1
        assert any(
            band["count"] == 1
            for band in payload["bands"]
            if band["band"] in {"[0,0.2)", "[0.4,0.6)", "[0.8,1.0]"}
        )

    print("PASS")