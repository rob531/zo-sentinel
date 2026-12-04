"""logic.py -- data/computation for the registry_verdict_drift_audit service.

Provides a single pure function that inspects the McpServerRegistry table and
identifies:
* “stale” servers that have not been re‑assessed within the requested window.
* “drifted” servers where the stored verdict does not match the trust_score
  band (trusted vs untrusted).

The router layer can call this function with a Session obtained via
Depends(get_session). The module also contains a self‑test that builds an
in‑memory SQLite database, seeds it with representative rows and verifies the
contract.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def _verdict_from_trust_score(score: float) -> str:
    """Map a numeric trust_score to the expected verdict string."""
    # Simple banding: ≥ 0.5 → "trusted", otherwise "untrusted".
    return "trusted" if score >= 0.5 else "untrusted"


def registry_verdict_drift_audit(
    db: Session, *, days: int
) -> Dict[str, Any]:
    """
    Analyse the server registry for stale assessments and verdict drift.

    Parameters
    ----------
    db:
        Active SQLAlchemy Session.
    days:
        Look‑back window in days. Servers whose ``last_assessed`` is older than
        ``now - days`` are considered stale.

    Returns
    -------
    dict
        ``{
            "days": int,
            "stale_count": int,
            "drifted": List[dict],
            "drift_rate": float,
        }`` where each drifted entry contains the full server record fields.
    """
    now = datetime.datetime.utcnow()
    cutoff = now - datetime.timedelta(days=days)

    # Pull all registry rows – the table is small enough for a full scan in this
    # context and keeps the logic straightforward.
    rows = db.execute(select(McpServerRegistry)).scalars().all()

    stale: List[McpServerRegistry] = []
    drifted: List[Dict[str, Any]] = []
    recent_total = 0

    for row in rows:
        # Determine staleness.
        if row.last_assessed is None or row.last_assessed < cutoff:
            stale.append(row)
            continue

        recent_total += 1

        # Verdict drift detection – only when a trust_score is present.
        if row.trust_score is not None:
            expected = _verdict_from_trust_score(row.trust_score)
            if row.verdict != expected:
                drifted.append(
                    {
                        "server_id": row.server_id,
                        "name": row.name,
                        "verdict": row.verdict,
                        "risk_tier": row.risk_tier,
                        "trust_score": row.trust_score,
                        "confidence": row.confidence,
                        "last_assessed": row.last_assessed,
                    }
                )

    stale_count = len(stale)
    drift_rate = len(drifted) / recent_total if recent_total else 0.0

    return {
        "days": days,
        "stale_count": stale_count,
        "drifted": drifted,
        "drift_rate": drift_rate,
    }


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base  # type: ignore  # Base is defined in the real app

    # In‑memory SQLite for the test.
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    db = SessionLocal()

    # Helper to add a server row.
    def add_server(
        *,
        server_id: str,
        name: str,
        verdict: str,
        risk_tier: str,
        trust_score: float,
        confidence: float,
        last_assessed: datetime.datetime | None,
    ) -> None:
        db.add(
            McpServerRegistry(
                server_id=server_id,
                name=name,
                verdict=verdict,
                risk_tier=risk_tier,
                trust_score=trust_score,
                confidence=confidence,
                last_assessed=last_assessed,
            )
        )

    now = datetime.datetime.utcnow()
    days_window = 7

    # 1. Stale server – last assessed beyond the window.
    add_server(
        server_id="stale-1",
        name="Stale Server",
        verdict="trusted",
        risk_tier="low",
        trust_score=0.9,
        confidence=1.0,
        last_assessed=now - datetime.timedelta(days=days_window + 1),
    )

    # 2. Drifted server – recent assessment but verdict mismatches trust_score.
    add_server(
        server_id="drift-1",
        name="Drifted Server",
        verdict="untrusted",  # mismatch: trust_score suggests trusted
        risk_tier="medium",
        trust_score=0.8,
        confidence=1.0,
        last_assessed=now,
    )

    # 3. Healthy server – recent and verdict matches trust_score.
    add_server(
        server_id="healthy-1",
        name="Healthy Server",
        verdict="trusted",
        risk_tier="high",
        trust_score=0.9,
        confidence=1.0,
        last_assessed=now,
    )

    # 4. Another recent server with matching verdict.
    add_server(
        server_id="healthy-2",
        name="Another Healthy",
        verdict="untrusted",
        risk_tier="low",
        trust_score=0.3,
        confidence=1.0,
        last_assessed=now,
    )

    db.commit()

    result = registry_verdict_drift_audit(db, days=days_window)

    assert result["stale_count"] == 1, "expected exactly one stale server"
    assert len(result["drifted"]) == 1, "expected exactly one drifted server"
    assert result["drifted"][0]["server_id"] == "drift-1", "drifted server_id mismatch"

    print("PASS")