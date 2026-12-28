"""Trust-score band matrix over the real MCP server registry."""

from __future__ import annotations

from typing import Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import case, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


BAND_LABELS = ("0-20", "20-40", "40-60", "60-80", "80-100")


def _band_expression():
    return case(
        (McpServerRegistry.trust_score < 20, "0-20"),
        (McpServerRegistry.trust_score < 40, "20-40"),
        (McpServerRegistry.trust_score < 60, "40-60"),
        (McpServerRegistry.trust_score < 80, "60-80"),
        else_="80-100",
    )


def build_trust_score_band_matrix(db: Session) -> Dict[str, object]:
    """Return the cross-tab of trust-score bands and registry sources."""
    band_expression = _band_expression()
    tier_expression = func.coalesce(McpServerRegistry.risk_tier, "unknown")
    source_expression = func.coalesce(McpServerRegistry.registry_source, "unknown")

    band_rows = db.execute(
        select(
            band_expression.label("band"),
            func.count().label("count"),
        )
        .where(McpServerRegistry.trust_score.is_not(None))
        .group_by(band_expression)
    ).all()

    band_counts = {band: 0 for band in BAND_LABELS}
    for row in band_rows:
        band_counts[row.band] = int(row.count)

    tier_rows = db.execute(
        select(
            band_expression.label("band"),
            tier_expression.label("tier"),
            func.count().label("count"),
        )
        .where(McpServerRegistry.trust_score.is_not(None))
        .group_by(band_expression, tier_expression)
    ).all()

    tier_counts: Dict[str, Dict[str, int]] = {
        band: {} for band in BAND_LABELS
    }
    for row in tier_rows:
        tier_counts.setdefault(row.band, {})[row.tier] = int(row.count)

    source_rows = db.execute(
        select(
            source_expression.label("source"),
            band_expression.label("band"),
            func.count().label("count"),
        )
        .where(McpServerRegistry.trust_score.is_not(None))
        .group_by(source_expression, band_expression)
    ).all()

    source_counts: Dict[str, Dict[str, int]] = {}
    for row in source_rows:
        source_counts.setdefault(row.source, {})[row.band] = int(row.count)

    bands: List[Dict[str, object]] = []
    for band in BAND_LABELS:
        bands.append(
            {
                "band": band,
                "count": band_counts.get(band, 0),
                "by_tier": tier_counts.get(band, {}),
            }
        )

    by_source = [
        {
            "source": source,
            "bands": {
                band: source_counts[source].get(band, 0)
                for band in BAND_LABELS
            },
        }
        for source in sorted(source_counts)
    ]

    unscored = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(McpServerRegistry.trust_score.is_(None))
        ).scalar_one()
    )

    return {
        "bands": bands,
        "by_source": by_source,
        "unscored": unscored,
    }


def trust_score_band_matrix(db: Session) -> Dict[str, object]:
    """Compatibility name for callers using the service name directly."""
    return build_trust_score_band_matrix(db)


def get_trust_score_band_matrix(db: Session) -> Dict[str, object]:
    """Return the trust-score band matrix."""
    return build_trust_score_band_matrix(db)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="selftest-10",
                    trust_score=10,
                    registry_source="npm",
                    risk_tier="CAUTION_LIMITED",
                ),
                McpServerRegistry(
                    server_id="selftest-35",
                    trust_score=35,
                    registry_source="npm",
                    risk_tier="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="selftest-55",
                    trust_score=55,
                    registry_source="pypi",
                    risk_tier="CAUTION_LIMITED",
                ),
                McpServerRegistry(
                    server_id="selftest-75",
                    trust_score=75,
                    registry_source="pypi",
                    risk_tier="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="selftest-90",
                    trust_score=90,
                    registry_source="npm",
                    risk_tier="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="selftest-null",
                    trust_score=None,
                    registry_source="npm",
                    risk_tier="UNKNOWN",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/trust-score-bands")
    def trust_score_bands(db: Session = Depends(get_session)):
        return build_trust_score_band_matrix(db)

    response = TestClient(that_app).get("/api/registry/trust-score-bands")
    assert response.status_code == 200
    payload = response.json()
    assert sum(band["count"] for band in payload["bands"]) == 5
    assert payload["unscored"] == 1
    assert next(
        band for band in payload["bands"] if band["band"] == "80-100"
    )["count"] == 1
    print("PASS")