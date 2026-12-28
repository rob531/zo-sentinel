"""logic.py -- the service's data/computation layer (one concern, one file).

Reads real cadence job runs through the app SQLAlchemy session and computes the
rows-affected distribution without changing application data.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def rows_affected_distribution(db: Session) -> Dict[str, object]:
    """Return the distribution of non-null ``rows_affected`` values."""
    total_runs = int(db.scalar(select(func.count()).select_from(CadenceJobRun)) or 0)
    banded = int(
        db.scalar(
            select(func.count())
            .select_from(CadenceJobRun)
            .where(CadenceJobRun.rows_affected.is_not(None))
        )
        or 0
    )
    max_rows_affected = db.scalar(
        select(func.max(CadenceJobRun.rows_affected))
    )

    band = case(
        (CadenceJobRun.rows_affected == 0, "0"),
        (
            (CadenceJobRun.rows_affected >= 1)
            & (CadenceJobRun.rows_affected <= 10),
            "1-10",
        ),
        (
            (CadenceJobRun.rows_affected >= 11)
            & (CadenceJobRun.rows_affected <= 100),
            "11-100",
        ),
        (
            (CadenceJobRun.rows_affected >= 101)
            & (CadenceJobRun.rows_affected <= 1000),
            "101-1000",
        ),
        (CadenceJobRun.rows_affected >= 1001, "1000+"),
        else_=None,
    ).label("band")

    grouped = db.execute(
        select(band, func.count(CadenceJobRun.id))
        .where(CadenceJobRun.rows_affected.is_not(None))
        .group_by(band)
    ).all()
    counts = {str(name): int(count) for name, count in grouped if name is not None}

    bounds = [
        ("0", 0, 0),
        ("1-10", 1, 10),
        ("11-100", 11, 100),
        ("101-1000", 101, 1000),
        ("1000+", 1001, None),
    ]
    bands: List[Dict[str, object]] = [
        {
            "band": name,
            "lower": lower,
            "upper": upper,
            "count": counts.get(name, 0),
        }
        for name, lower, upper in bounds
    ]

    return {
        "total_runs": total_runs,
        "banded": banded,
        "bands": bands,
        "max_rows_affected": (
            int(max_rows_affected) if max_rows_affected is not None else None
        ),
    }


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_app = FastAPI()
    engine = create_engine("sqlite:///:memory:")
    CadenceJobRun.__table__.create(engine)
    TestSession = sessionmaker(bind=engine)

    @test_app.get("/distribution")
    def distribution(db: Session = Depends(get_session)) -> Dict[str, object]:
        return rows_affected_distribution(db)

    with TestSession() as session:
        test_app.dependency_overrides[get_session] = lambda: session
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="self-test-1",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    rows_affected=0,
                ),
                CadenceJobRun(
                    id=2,
                    job="self-test-2",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    rows_affected=5,
                ),
                CadenceJobRun(
                    id=3,
                    job="self-test-3",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    rows_affected=500,
                ),
                CadenceJobRun(
                    id=4,
                    job="self-test-4",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    rows_affected=None,
                ),
            ]
        )
        session.commit()

        result = rows_affected_distribution(session)
        assert result["banded"] == 3
        assert result["bands"][1]["count"] == 1

    print("PASS")