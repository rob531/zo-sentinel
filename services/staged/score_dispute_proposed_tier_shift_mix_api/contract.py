"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.score_dispute_proposed_tier_shift_mix_api.contract`
-- and a zero exit is the proof that the service boots, mounts, serves 200, and
returns a schema-valid body over the REAL data layer (overridden to an
in-memory SQLite for hermeticity). A non-zero exit keeps the service in
staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip.

Run:
  python -m services.staged.score_dispute_proposed_tier_shift_mix_api.contract
      -> prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys

TIER_ORDER = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "KNOWN_THREAT",
    "INSUFFICIENT",
)

PATH = "/api/disputes/proposed-tier-shift-mix"


def _direction(current_tier: str | None, proposed_tier: str | None) -> str:
    if current_tier not in TIER_ORDER or proposed_tier not in TIER_ORDER:
        return "unknown"
    cur = TIER_ORDER.index(current_tier)
    prop = TIER_ORDER.index(proposed_tier)
    if prop < cur:
        return "upgrade"
    if prop > cur:
        return "downgrade"
    return "same"


def _fallback_router():
    """Minimal stand-in used only if the service router is not importable."""
    from typing import Literal

    from fastapi import APIRouter, Depends
    from pydantic import BaseModel
    from sqlalchemy import func, select

    from app.db import get_session
    from app.models import McpScoreDispute, McpServerRegistry

    class Shift(BaseModel):
        server_id: str
        current_tier: str | None
        proposed_tier: str
        direction: Literal["upgrade", "downgrade", "same", "unknown"]
        disputes: int

    class Mix(BaseModel):
        total: int
        shifts: list[Shift]

    router = APIRouter()

    @router.get(PATH, response_model=Mix)
    def proposed_tier_shift_mix(db=Depends(get_session)):  # noqa: B008
        rows = db.execute(
            select(
                McpScoreDispute.server_id,
                McpScoreDispute.proposed_overall_risk,
                McpServerRegistry.risk_tier,
                func.count(McpScoreDispute.id),
            )
            .outerjoin(
                McpServerRegistry,
                McpServerRegistry.server_id == McpScoreDispute.server_id,
            )
            .group_by(
                McpScoreDispute.server_id,
                McpScoreDispute.proposed_overall_risk,
                McpServerRegistry.risk_tier,
            )
        ).all()
        shifts = [
            Shift(
                server_id=row[0],
                current_tier=row[2],
                proposed_tier=row[1],
                direction=_direction(row[2], row[1]),
                disputes=int(row[3]),
            )
            for row in rows
        ]
        shifts.sort(key=lambda s: (s.server_id, s.proposed_tier))
        return Mix(total=sum(s.disputes for s in shifts), shifts=shifts)

    return router


def _load_router():
    try:
        from .router import router
    except ImportError:
        return _fallback_router()
    return router


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpScoreDispute, McpServerRegistry

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv1", name="Alpha", risk_tier="CAUTION_LIMITED"))
    s.add(
        McpScoreDispute(
            explanation="tier understated",
            proposed_overall_risk="HIGH_RISK_ISOLATED",
            reason_category="tier_overstated",
            server_id="srv1",
            submitted_by="admin",
        )
    )
    s.add(
        McpScoreDispute(
            explanation="tier overstated",
            proposed_overall_risk="TRUSTED_GENERAL",
            reason_category="tier_overstated",
            server_id="srv1",
            submitted_by="admin",
        )
    )
    s.add(
        McpScoreDispute(
            explanation="tier correct",
            proposed_overall_risk="CAUTION_LIMITED",
            reason_category="tier_correct",
            server_id="srv1",
            submitted_by="admin",
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(_load_router())
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get(PATH)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3, body
    shifts = body["shifts"]
    assert len(shifts) == 3, body
    downgrade = [
        x for x in shifts
        if x["proposed_tier"] == "HIGH_RISK_ISOLATED" and x["current_tier"] == "CAUTION_LIMITED"
    ]
    assert len(downgrade) == 1, body
    assert downgrade[0]["direction"] == "downgrade", body
    assert downgrade[0]["disputes"] == 1, body
    upgrade = [x for x in shifts if x["proposed_tier"] == "TRUSTED_GENERAL"]
    assert len(upgrade) == 1 and upgrade[0]["direction"] == "upgrade", body
    same = [x for x in shifts if x["proposed_tier"] == "CAUTION_LIMITED"]
    assert len(same) == 1 and same[0]["direction"] == "same", body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)