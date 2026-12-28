"""logic.py -- freshness computation profiling over the real application data layer."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _field(row: Any, name: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(name, default)
    return getattr(row, name, default)


def _iso8601(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    return str(value)


def compute_seconds_profile(rows: Iterable[Any]) -> dict:
    """Build a freshness compute-time profile from FreshnessStat rows."""
    surfaces: list[dict] = []
    for row in rows:
        compute_seconds = float(_field(row, "compute_seconds", 0.0) or 0.0)
        surfaces.append(
            {
                "surface": str(_field(row, "surface", "")),
                "compute_seconds": compute_seconds,
                "computed_at": _iso8601(_field(row, "computed_at")),
                "slow": compute_seconds > 5.0,
            }
        )

    if surfaces:
        avg_compute_seconds = sum(
            surface["compute_seconds"] for surface in surfaces
        ) / len(surfaces)
        slowest = max(
            surfaces,
            key=lambda surface: surface["compute_seconds"],
        )
        slowest_surface = slowest["surface"]
    else:
        avg_compute_seconds = 0.0
        slowest_surface = None

    return {
        "surfaces": surfaces,
        "slowest_surface": slowest_surface,
        "avg_compute_seconds": avg_compute_seconds,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="surface-a",
                    payload={"seed": True},
                    compute_seconds=0.5,
                    computed_at=datetime.now(timezone.utc),
                ),
                FreshnessStat(
                    surface="surface-b",
                    payload={"seed": True},
                    compute_seconds=9.0,
                    computed_at=datetime.now(timezone.utc),
                ),
                FreshnessStat(
                    surface="surface-c",
                    payload={"seed": True},
                    compute_seconds=1.0,
                    computed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/freshness/compute-seconds")
    def compute_seconds_endpoint(
        limit: int = 100,
        db: Session = Depends(get_session),
    ):
        rows = db.execute(
            select(FreshnessStat)
            .order_by(FreshnessStat.compute_seconds.desc())
            .limit(limit)
        ).scalars().all()
        return compute_seconds_profile(rows)

    with TestClient(test_app) as client:
        response = client.get("/api/freshness/compute-seconds")
        assert response.status_code == 200
        result = response.json()
        assert len(result["surfaces"]) == 3
        assert result["slowest_surface"] == "surface-b"
        assert abs(result["avg_compute_seconds"] - (0.5 + 9.0 + 1.0) / 3) <= 0.01

    print("PASS")


if __name__ == "__main__":
    _self_test()