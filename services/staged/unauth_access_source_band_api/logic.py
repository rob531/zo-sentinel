"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


_BAND_LABELS = ("0", "1", "2-3", "4-9", "10+")
_BANDS = {label: {"band": label, "source_count": 0, "row_count": 0} for label in _BAND_LABELS}


def _band_for_count(count: int) -> str:
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count <= 3:
        return "2-3"
    if count <= 9:
        return "4-9"
    return "10+"


def source_band_summary(db: Session) -> Dict[str, Any]:
    """Summarize unauth-access rows by source and source-count band."""
    rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .group_by(McpUnauthAccess.source)
    ).all()

    bands = {
        label: {"band": label, "source_count": 0, "row_count": 0}
        for label in _BAND_LABELS
    }
    total_sources = 0
    total_rows = 0

    for source, count in rows:
        count = int(count)
        band = _band_for_count(count)
        bands[band]["source_count"] += 1
        bands[band]["row_count"] += count
        total_sources += 1
        total_rows += count

    return {
        "total_sources": total_sources,
        "total_rows": total_rows,
        "bands": [bands[label] for label in _BAND_LABELS],
    }


def source_band_histogram(db: Session) -> Dict[str, Any]:
    """Alias for source_band_summary."""
    return source_band_summary(db)


def get_source_band_summary(db: Session) -> Dict[str, Any]:
    """Alias for source_band_summary."""
    return source_band_summary(db)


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
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    try:
        source_counts = {"alpha": 1, "beta": 2, "gamma": 5}
        server_number = 0
        for source, count in source_counts.items():
            for _ in range(count):
                server_number += 1
                db.add(
                    McpUnauthAccess(
                        server_id=f"server-{server_number}",
                        url=f"https://example.test/{server_number}",
                        unauth_access=True,
                        source=source,
                    )
                )
        db.commit()

        that_app = FastAPI()

        @that_app.get("/api/unauth-access/source-band")
        def source_band_endpoint(db: Session = Depends(get_session)):
            return source_band_summary(db)

        def override_session():
            yield db

        that_app.dependency_overrides[get_session] = override_session
        with TestClient(that_app) as client:
            response = client.get("/api/unauth-access/source-band")

        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == server_number
        assert any(band["source_count"] >= 1 for band in payload["bands"])
    finally:
        db.close()
        engine.dispose()

    print("PASS")