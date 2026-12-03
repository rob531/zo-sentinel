"""logic.py -- data/computation layer for advisory_severity_ecosystem service.

Provides a pure function `collect_severity_ecosystem` that aggregates
vulnerability advisory data. The router imports this function and supplies a
SQLAlchemy Session via FastAPI's dependency injection.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory


def collect_severity_ecosystem(db: Session) -> Dict:
    """Aggregate advisory data by severity and ecosystem.

    Returns a mapping with the following shape:
    {
        "severity": [
            {"severity": <str>, "count": <int>, "distinct_packages": <int>},
            ...
        ],
        "ecosystem": [
            {"ecosystem": <str>, "count": <int>, "distinct_packages": <int>},
            ...
        ],
        "totals": {
            "advisories": <int>,
            "distinct_ecosystems": <int>,
        },
        "median_age_days": <float>,
    }
    """
    # ---- severity aggregation -------------------------------------------------
    severity_rows = db.execute(
        select(
            VulnAdvisory.severity,
            func.count(),
            func.count(func.distinct(VulnAdvisory.package)),
        ).group_by(VulnAdvisory.severity)
    ).all()
    severity_list: List[Dict] = []
    for sev, cnt, distinct_pkg in severity_rows:
        severity_list.append(
            {
                "severity": sev or "unknown",
                "count": int(cnt),
                "distinct_packages": int(distinct_pkg),
            }
        )

    # ---- ecosystem aggregation ------------------------------------------------
    ecosystem_rows = db.execute(
        select(
            VulnAdvisory.ecosystem,
            func.count(),
            func.count(func.distinct(VulnAdvisory.package)),
        ).group_by(VulnAdvisory.ecosystem)
    ).all()
    ecosystem_list: List[Dict] = []
    for eco, cnt, distinct_pkg in ecosystem_rows:
        ecosystem_list.append(
            {
                "ecosystem": eco or "unknown",
                "count": int(cnt),
                "distinct_packages": int(distinct_pkg),
            }
        )

    # ---- totals ----------------------------------------------------------------
    total_advisories = db.scalar(select(func.count()).select_from(VulnAdvisory)) or 0
    distinct_ecosystems = (
        db.scalar(select(func.count(func.distinct(VulnAdvisory.ecosystem)))) or 0
    )

    # ---- median age (days) ----------------------------------------------------
    age_days: List[float] = []
    age_rows = db.execute(
        select(VulnAdvisory.published_at, VulnAdvisory.fetched_at)
    ).all()
    for published, fetched in age_rows:
        if published is None or fetched is None:
            continue
        # ensure datetime objects
        if isinstance(published, str):
            published = datetime.fromisoformat(published)
        if isinstance(fetched, str):
            fetched = datetime.fromisoformat(fetched)
        delta = fetched - published
        age_days.append(delta.total_seconds() / 86_400)  # seconds per day

    median_age = float(median(age_days)) if age_days else 0.0

    return {
        "severity": severity_list,
        "ecosystem": ecosystem_list,
        "totals": {
            "advisories": int(total_advisories),
            "distinct_ecosystems": int(distinct_ecosystems),
        },
        "median_age_days": median_age,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base to create tables in the temporary SQLite DB.
    # The base is defined in app.db; importing it does not affect the production
    # engine because we bind a new in‑memory engine explicitly.
    from app.db import Base  # type: ignore

    # In‑memory SQLite engine for the self‑test.
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed test data.
    with SessionLocal() as session:
        now = datetime.utcnow()
        advs = [
            # critical severity, ecosystem A
            VulnAdvisory(
                id=1,
                severity="critical",
                ecosystem="ecosystem_a",
                package="pkg1",
                published_at=now - timedelta(days=10),
                fetched_at=now - timedelta(days=5),
                feed="feed1",
                source_url="https://example.com/1",
            ),
            VulnAdvisory(
                id=2,
                severity="critical",
                ecosystem="ecosystem_a",
                package="pkg2",
                published_at=now - timedelta(days=12),
                fetched_at=now - timedelta(days=6),
                feed="feed1",
                source_url="https://example.com/2",
            ),
            # high severity, ecosystem B
            VulnAdvisory(
                id=3,
                severity="high",
                ecosystem="ecosystem_b",
                package="pkg3",
                published_at=now - timedelta(days=8),
                fetched_at=now - timedelta(days=4),
                feed="feed2",
                source_url="https://example.com/3",
            ),
            # medium severity, ecosystem B
            VulnAdvisory(
                id=4,
                severity="medium",
                ecosystem="ecosystem_b",
                package="pkg4",
                published_at=now - timedelta(days=7),
                fetched_at=now - timedelta(days=3),
                feed="feed2",
                source_url="https://example.com/4",
            ),
            # medium severity, ecosystem A (different package)
            VulnAdvisory(
                id=5,
                severity="medium",
                ecosystem="ecosystem_a",
                package="pkg5",
                published_at=now - timedelta(days=6),
                fetched_at=now - timedelta(days=2),
                feed="feed1",
                source_url="https://example.com/5",
            ),
        ]
        session.add_all(advs)
        session.commit()

        result = collect_severity_ecosystem(session)

        # Assertions per contract.
        assert isinstance(result, dict)
        assert len(result["severity"]) == 3  # critical, high, medium
        crit_entry = next(
            (s for s in result["severity"] if s["severity"] == "critical"), None
        )
        assert crit_entry is not None and crit_entry["count"] == 2
        assert result["totals"]["distinct_ecosystems"] == 2

        print("PASS")