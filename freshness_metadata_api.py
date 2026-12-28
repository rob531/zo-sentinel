"""freshness_metadata_api.py -- GET /api/servers/{id}/freshness (P1 gate).

THE LINE sequencing (council roadmap 2026-07-02 + docs/DESIGN_NEXT_BUILD_
TARGETS_2026_07.md): freshness surfaces land BEFORE any keyed/agent-facing/
badge surface, and nothing signed/keyed ships against data older than its
declared SLA. This module IS that surface -- the one every keyed/badge feature
(e.g. scorecard_badge_api, merged #1311 but deliberately unmounted) gates on.

Shape: {server_id, last_scored_at, model_version, sla_days, sla_status}
  sla_status: FRESH | STALE | UNKNOWN  (never scored => honest UNKNOWN, no guess)
Computed from mcp_llm_axis_scores.scored_at (the server's newest score row)
vs the declared SLA (env FRESHNESS_SLA_DAYS, default 30).

Exemplar: vuln_exposure_api.py (same per-server GET shape + honest-degrade
semantics). Imports the REAL app data layer -- no stubs.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from serving_model_allowlist import serving_model_allowlist
from verdict_breakdown_api import Principal, _answering_id, _withheld_ids, get_principal

router = APIRouter(prefix="/api", tags=["freshness"])

from freshness_gate import sla_days as _shared_sla_days  # ONE number (CofC 7/14)

FRESH, STALE, UNKNOWN = "FRESH", "STALE", "UNKNOWN"


def sla_days() -> int:
    """Delegates to freshness_gate: the SLA is declared in exactly one place.

    This module used to default to 30 days while the operational SLA (watch,
    council doctrine) was 7 -- so 11-day-old scores were reported FRESH. That
    divergence WAS the silent-staleness bug. Never re-introduce a second number.
    """
    return _shared_sla_days()


def server_freshness(db: Session, server_id: str,
                     now: Optional[datetime] = None) -> dict:
    """Pure business fn. UNKNOWN when the server has never been scored --
    downstream keyed surfaces MUST treat UNKNOWN as not-fresh (fail closed).

    Freshness is read from the listing GET /api/verdict/{id} answers with (r11-334): an alias
    listing answers with its canonical (verdict_breakdown_api._answering_id, pool-safe), so the
    age reported is the age of the score actually served. On prod 2026-12-28 (main 9a36ddb6)
    181/200 sampled alias listings got their own rows' age here instead, 111 of them UNKNOWN
    (never scored) while /api/verdict served a scored canonical. requested_server_id (additive)
    is the id asked for when it differs. IDENTITY_RESOLVE=0 restores per-listing answers.
    When the operator arms SERVING_FULL_MODEL_ALLOWLIST, only rows on it count, as in
    _latest_model_version: an off-allowlist write is never served, so it can't make a score FRESH.

    A scored held-back pool listing (verdict_breakdown_api._withheld_ids, the /api/verdict rule) is
    answered as GET /api/verdict/{id} answers it, "withheld": no scored_at, no model_version, and
    sla_status UNKNOWN, so is_fresh() fails closed and no keyed/badge surface passes the gate for a
    rating the public page hides (r11-337). tier_withheld=True marks it (additive). A failed pool
    read withholds, as in _withheld_ids. An unscored pool listing stays UNKNOWN, as verdict's
    "unassessed"."""
    requested = server_id
    if db.get(McpServerRegistry, server_id) is not None:   # get_verdict's exact rule
        server_id = _answering_id(db, server_id)
    q = (select(McpLlmAxisScore.scored_at, McpLlmAxisScore.model_version)
         .where(McpLlmAxisScore.server_id == server_id,
                McpLlmAxisScore.scored_at.is_not(None)))
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        q = q.where(McpLlmAxisScore.model_version.in_(allowlist))
    row = db.execute(
        q.order_by(McpLlmAxisScore.scored_at.desc(),
                   McpLlmAxisScore.model_version.desc())
        .limit(1)).first()
    days = sla_days()
    out = {"server_id": server_id}
    if requested != server_id:
        out["requested_server_id"] = requested
    if row is None:
        return {**out, "last_scored_at": None,
                "model_version": None, "sla_days": days, "sla_status": UNKNOWN}
    if server_id in _withheld_ids(db, [server_id]):
        return {**out, "last_scored_at": None, "model_version": None, "sla_days": days,
                "sla_status": UNKNOWN, "tier_withheld": True}
    scored_at, model_version = row
    now = now or datetime.utcnow()
    status = FRESH if now - scored_at <= timedelta(days=days) else STALE
    return {**out, "last_scored_at": scored_at.isoformat(),
            "model_version": model_version, "sla_days": days,
            "sla_status": status}


def is_fresh(db: Session, server_id: str) -> bool:
    """The gate helper for keyed/badge consumers: True ONLY on FRESH.
    STALE and UNKNOWN both fail closed (THE LINE)."""
    return server_freshness(db, server_id)["sla_status"] == FRESH


@router.get("/servers/{server_id}/freshness")
def get_server_freshness(server_id: str, db: Session = Depends(get_session),
                         principal: Principal = Depends(get_principal)) -> dict:
    return server_freshness(db, server_id)


if __name__ == "__main__":
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    now = datetime.utcnow()
    s.add_all([
        # fresh server: scored yesterday on v3
        McpLlmAxisScore(id=1, server_id="fresh1", axis_name="overall_risk",
                        model_version="v3.0", scored_at=now - timedelta(days=1)),
        # ...with an OLDER row too (newest must win)
        McpLlmAxisScore(id=2, server_id="fresh1", axis_name="auth_strength",
                        model_version="v2.1", scored_at=now - timedelta(days=200)),
        # stale server: newest row far past the SLA
        McpLlmAxisScore(id=3, server_id="stale1", axis_name="overall_risk",
                        model_version="v2.1", scored_at=now - timedelta(days=45)),
    ])
    s.commit()
    f = server_freshness(s, "fresh1")
    assert f["sla_status"] == "FRESH" and f["model_version"] == "v3.0", f
    assert f["sla_days"] == 7 and f["last_scored_at"] is not None
    assert server_freshness(s, "stale1")["sla_status"] == "STALE"
    u = server_freshness(s, "never-scored")
    assert u["sla_status"] == "UNKNOWN" and u["last_scored_at"] is None
    # declared-SLA tunability: at 60d the 45d-old score is FRESH again
    os.environ["FRESHNESS_SLA_DAYS"] = "60"
    assert server_freshness(s, "stale1")["sla_status"] == "FRESH"
    os.environ.pop("FRESHNESS_SLA_DAYS", None)
    # the gate helper fails closed on both STALE and UNKNOWN
    assert is_fresh(s, "fresh1") is True
    assert is_fresh(s, "stale1") is False and is_fresh(s, "nope") is False
    print("PASS")
