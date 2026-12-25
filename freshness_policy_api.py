"""freshness_policy_api.py -- the public, auditable statement of THE LINE.

GET /freshness/policy answers, without credentials:
  - what the declared SLA is,
  - whether the corpus is currently breaching it,
  - and WHICH surface classes fail closed vs fail visible.

This is a PUBLIC surface: it always serves, even (especially) when the answer
is "we are stale". Publishing the breach is the honest move; hiding it behind
auth is how a moat rots for 11 days unnoticed (2026-07-14).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session
from app.read_surface_guard import SNAPSHOT_REFRESH_SECONDS, SNAPSHOT_TTL_SECONDS, SharedSnapshot
from freshness_gate import fleet_freshness, served_freshness, sla_days

router = APIRouter(tags=["freshness"])

ENFORCEMENT = {
    "keyed": {
        "policy": "fail_closed",
        "on_stale": "503 stale_data",
        "surfaces": ["badge_api", "claim_flow", "webhooks",
                     "api_key_authenticated", "signed_scan_output"],
    },
    "public": {
        "policy": "fail_visible",
        "on_stale": "200 with freshness label",
        "surfaces": ["/freshness", "/freshness/policy", "score_views",
                     "search", "/perspectives", "/ask"],
    },
}


# corpus.status reads ONE row (the newest in the table): it says the pipeline is
# alive, not that what we serve is within SLA. served{} is the per-server answer
# (r11-183). It is a GROUP BY over every score row, so ONE elected worker computes
# it on the snapshot cadence (FU-667 band key 667007) and the route peeks O(1).
# Cold -> "warming", never a fabricated zero; the route itself always serves.
_served_snapshot = SharedSnapshot(
    "freshness_policy_served", served_freshness, SessionLocal, advisory_lock_key=667007,
    ttl_seconds=SNAPSHOT_TTL_SECONDS, refresh_interval_seconds=SNAPSHOT_REFRESH_SECONDS)

CORPUS_BASIS = ("corpus.status / breaching_sla / corpus_age_days read the single newest "
                "score row in the table (is the scoring pipeline alive), not the age of "
                "what each server is served; served{} counts servers by the age of "
                "their own served score against the same SLA.")


def _served(db: Session) -> dict:
    snap = _served_snapshot.peek(db, max_age_seconds=SNAPSHOT_TTL_SECONDS)
    if snap is None:
        return {"status": "warming",
                "detail": "per-server freshness snapshot not computed yet; retry shortly"}
    return snap


@router.get("/freshness/policy")
def freshness_policy(db: Session = Depends(get_session)) -> dict:
    fleet = fleet_freshness(db)
    return {
        "sla_days": sla_days(),
        "corpus": fleet,
        "corpus_basis": CORPUS_BASIS,
        "served": _served(db),
        "enforcement": ENFORCEMENT,
        "line": ("no signed/keyed surface on stale data; "
                 "public surfaces serve, labelled honestly"),
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
