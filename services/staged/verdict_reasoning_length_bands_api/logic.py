"""logic.py -- verdict reasoning length band computation over the app registry."""

from __future__ import annotations

from typing import Dict

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = (
    ("0", 0, 0),
    ("1-200", 1, 200),
    ("201-500", 201, 500),
    ("501-1000", 501, 1000),
    ("1001+", 1001, None),
)


def verdict_reasoning_length_bands(db: Session) -> Dict[str, object]:
    """Return character-length bands and verdict counts for the registry."""
    reasoning_length = func.coalesce(
        func.length(McpServerRegistry.verdict_reasoning), 0
    )
    band = case(
        (reasoning_length <= 0, "0"),
        (reasoning_length <= 200, "1-200"),
        (reasoning_length <= 500, "201-500"),
        (reasoning_length <= 1000, "501-1000"),
        else_="1001+",
    )

    band_rows = db.execute(
        select(band.label("band"), func.count().label("count"))
        .select_from(McpServerRegistry)
        .group_by(band)
    ).all()
    band_counts = {str(row.band): int(row.count) for row in band_rows}

    verdict_rows = db.execute(
        select(McpServerRegistry.verdict, func.count().label("count"))
        .select_from(McpServerRegistry)
        .group_by(McpServerRegistry.verdict)
    ).all()
    verdict_breakdown: Dict[str, int] = {}
    for verdict, count in verdict_rows:
        verdict_breakdown[verdict or "unknown"] = int(count)

    total = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry)
        ).scalar()
        or 0
    )
    null_count = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(
                or_(
                    McpServerRegistry.verdict_reasoning.is_(None),
                    func.length(McpServerRegistry.verdict_reasoning) == 0,
                )
            )
        ).scalar()
        or 0
    )

    return {
        "bands": [
            {
                "band": name,
                "min_chars": minimum,
                "max_chars": maximum,
                "count": band_counts.get(name, 0),
            }
            for name, minimum, maximum in _BANDS
        ],
        "total": total,
        "null_count": null_count,
        "verdict_breakdown": verdict_breakdown,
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
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="length-band-self-test-1",
                    verdict="safe",
                    verdict_reasoning="",
                ),
                McpServerRegistry(
                    server_id="length-band-self-test-2",
                    verdict="review",
                    verdict_reasoning="x" * 50,
                ),
                McpServerRegistry(
                    server_id="length-band-self-test-3",
                    verdict="unsafe",
                    verdict_reasoning="y" * 300,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/verdict-reasoning-length-bands")
    def get_length_bands(db: Session = Depends(get_session)):
        return verdict_reasoning_length_bands(db)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/registry/verdict-reasoning-length-bands"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["null_count"] == 1
    counts = {item["band"]: item["count"] for item in payload["bands"]}
    assert counts["1-200"] == 1
    assert counts["201-500"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()