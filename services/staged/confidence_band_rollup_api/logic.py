"""Data and computation layer for the confidence-band rollup service."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


BANDS = ("low", "medium", "high", "unassayed")


def confidence_band_rollup(
    db: Session, days: int = 30, axis: str = "overall_risk"
) -> Dict[str, object]:
    """Return the model-certainty distribution for an optional axis and window."""
    cutoff = datetime.utcnow() - timedelta(days=int(days))

    band = case(
        (McpLlmAxisScore.p_top.is_(None), "unassayed"),
        (McpLlmAxisScore.p_top < 0.4, "low"),
        (McpLlmAxisScore.p_top < 0.7, "medium"),
        else_="high",
    ).label("band")

    rows = db.execute(
        select(
            band,
            func.count(McpLlmAxisScore.id).label("rows"),
            func.count(distinct(McpLlmAxisScore.server_id)).label("servers"),
        )
        .where(
            McpLlmAxisScore.axis_name == axis,
            McpLlmAxisScore.scored_at >= cutoff,
        )
        .group_by(band)
    ).all()

    counts = {
        name: {"band": name, "rows": 0, "servers": 0}
        for name in BANDS
    }
    for name, row_count, server_count in rows:
        counts[str(name)] = {
            "band": str(name),
            "rows": int(row_count),
            "servers": int(server_count),
        }

    band_list: List[Dict[str, object]] = [counts[name] for name in BANDS]
    return {
        "days": int(days),
        "axis": str(axis),
        "bands": band_list,
        "total": sum(int(item["rows"]) for item in band_list),
    }


def _self_test() -> None:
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
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    session = SessionLocal()
    try:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="overall_risk",
                    model_version="test",
                    server_id="server-1",
                    p_top=0.1,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="overall_risk",
                    model_version="test",
                    server_id="server-2",
                    p_top=0.2,
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="overall_risk",
                    model_version="test",
                    server_id="server-3",
                    p_top=0.5,
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="overall_risk",
                    model_version="test",
                    server_id="server-4",
                    p_top=0.9,
                ),
                McpLlmAxisScore(
                    id=5,
                    axis_name="overall_risk",
                    model_version="test",
                    server_id="server-5",
                    p_top=None,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    test_app = FastAPI()

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/dashboard/confidence-bands")
    def confidence_bands(
        days: int = 30,
        axis: str = "overall_risk",
        db: Session = Depends(get_session),
    ):
        return confidence_band_rollup(db, days=days, axis=axis)

    response = TestClient(test_app).get(
        "/api/dashboard/confidence-bands", params={"days": 30, "axis": "overall_risk"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    assert len(payload["bands"]) == 4
    assert next(item for item in payload["bands"] if item["band"] == "unassayed")["rows"] == 1
    assert all("rows" in item and "servers" in item for item in payload["bands"])
    print("PASS")


if __name__ == "__main__":
    _self_test()