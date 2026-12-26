"""perspective_diff_service.py -- trust-diff: the alerting attach point.

The reason Perspectives exist as a UNIT (FATHER + the product concept): "alert
me when anything in MY view changes tier". snapshot_perspective() persists the
perspective's current membership {server_id: risk_tier}; diff_perspective()
compares live membership vs the last snapshot -> {entered, left, tier_changed}
and queues ONE in-app notification row per change (PerspectiveEvent). No
external connectors (deliberately parked -- per-customer credential
segmentation), so webhooks later attach here without rework.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent, PerspectiveSnapshot
from facet_enum_service import latest_global_model_version
from perspective_query_api import _LATEST, query_membership
from verdict_breakdown_api import Principal, get_principal, require_admin

router = APIRouter(prefix="/api", tags=["perspectives"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def current_membership(db: Session, perspective: Perspective,
                       model_version=_LATEST) -> Dict[str, str]:
    """Live {server_id: risk_tier} for a perspective. v1.2: tuple-only SQL via
    query_membership -- the v1.1 path hydrated the FULL ORM result with
    page_size=1e9 AND computed facet counts, which made every trust-diff click
    a 10-20s stall (treewalk 2026-07-03)."""
    return query_membership(db, perspective.facet_filters or {}, model_version)


def _aliases(db: Session, ids) -> set:
    """The ids that are alias listings now. Empty when identity resolution is off."""
    from app.identity import enabled
    from app.models import ServerIdentity
    ids = sorted(ids)
    if not ids or not enabled():
        return set()
    out: set = set()
    for i in range(0, len(ids), 5000):
        out.update(db.execute(select(ServerIdentity.server_id).where(
            ServerIdentity.server_id.in_(ids[i:i + 5000]),
            ServerIdentity.canonical_server_id != ServerIdentity.server_id)).scalars())
    return out


def _uses_axis(perspective: Perspective) -> bool:
    return any(str(k).startswith("axis:") for k in (perspective.facet_filters or {}))


def snapshot_perspective(db: Session, perspective_id: str) -> PerspectiveSnapshot:
    p = db.get(Perspective, perspective_id)
    if p is None:
        raise ValueError("perspective not found")
    # r11-166: read the model, stamp, then compute membership pinned to that model, so
    # diff_perspective's as_of=taken_at reconstruction returns the model actually used
    # (a batch landing mid-snapshot can no longer mislabel the baseline).
    mv = latest_global_model_version(db)
    taken_at = _now()
    snap = PerspectiveSnapshot(perspective_id=perspective_id, taken_at=taken_at,
                               membership=current_membership(db, p, model_version=mv))
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


def last_snapshot(db: Session, perspective_id: str) -> Optional[PerspectiveSnapshot]:
    return db.execute(
        select(PerspectiveSnapshot)
        .where(PerspectiveSnapshot.perspective_id == perspective_id)
        .order_by(PerspectiveSnapshot.taken_at.desc(), PerspectiveSnapshot.id.desc())
        .limit(1)
    ).scalars().first()


def diff_perspective(db: Session, perspective_id: str,
                     queue_events: bool = True) -> dict:
    """Diff live membership vs the last snapshot. Queues PerspectiveEvent rows
    (one per change) unless queue_events=False. No snapshot yet -> everything
    is baseline, no events (first snapshot defines the reference)."""
    p = db.get(Perspective, perspective_id)
    if p is None:
        raise ValueError("perspective not found")
    prior = last_snapshot(db, perspective_id)
    live = current_membership(db, p)
    if prior is None:
        return {"baseline": True, "entered": [], "left": [], "tier_changed": [],
                "live_count": len(live)}
    old: Dict[str, str] = dict(prior.membership or {})

    # r11-166 LIKE-WITH-LIKE. Axis facets resolve against ONE global model_version (the
    # newest scored_at row anywhere), and that flips with whichever scoring batch wrote
    # last (prod: v3.4 12-22, v3.0 12-23, v3.4 12-25). Diffing a snapshot taken under one
    # model against live membership under the other queued ~230-260k entered/left events
    # per cycle for servers that changed nothing. Compare under the model the snapshot was
    # taken with; the caller re-baselines under the current model afterwards.
    model_boundary = None
    if _uses_axis(p) and prior.taken_at is not None:
        mv_now = latest_global_model_version(db)
        mv_prior = latest_global_model_version(db, as_of=prior.taken_at)
        if mv_prior is not None and mv_prior != mv_now:
            live_now_count = len(live)
            live = current_membership(db, p, model_version=mv_prior)
            model_boundary = {"prior_model": mv_prior, "current_model": mv_now,
                              "live_count_current_model": live_now_count}

    entered = sorted(set(live) - set(old))
    # r11-245: membership now counts servers, not listings. A snapshot taken before that
    # (or before an identity sync made a listing an alias) still holds alias listings;
    # they did not leave the view, they are the same server as its canonical.
    left = sorted(set(old) - set(live) - _aliases(db, set(old) - set(live)))
    tier_changed: List[dict] = [
        {"server_id": sid, "old": old[sid], "new": live[sid]}
        for sid in sorted(set(live) & set(old)) if old[sid] != live[sid]]

    if queue_events:
        for sid in entered:
            db.add(PerspectiveEvent(perspective_id=perspective_id, server_id=sid,
                                    change_type="entered", new_tier=live[sid],
                                    created_at=_now()))
        for sid in left:
            db.add(PerspectiveEvent(perspective_id=perspective_id, server_id=sid,
                                    change_type="left", old_tier=old[sid],
                                    created_at=_now()))
        for ch in tier_changed:
            db.add(PerspectiveEvent(perspective_id=perspective_id,
                                    server_id=ch["server_id"],
                                    change_type="tier_changed",
                                    old_tier=ch["old"], new_tier=ch["new"],
                                    created_at=_now()))
        db.commit()

    return {"baseline": False, "entered": entered, "left": left,
            "tier_changed": tier_changed, "live_count": len(live),
            "model_boundary": model_boundary,
            "snapshot_at": prior.taken_at.isoformat() if prior.taken_at else None}


@router.post("/perspectives/{perspective_id}/snapshot")
def take_snapshot(perspective_id: str, db: Session = Depends(get_session),
                  principal: Principal = Depends(require_admin)) -> dict:
    try:
        snap = snapshot_perspective(db, perspective_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Perspective not found")
    return {"snapshot_id": snap.id, "taken_at": snap.taken_at.isoformat(),
            "members": len(snap.membership or {})}


DIFF_SAMPLE_DEFAULT = 50   # what perspective_tree_view.html renders per list
DIFF_SAMPLE_MAX = 1000
_DIFF_LISTS = ("entered", "left", "tier_changed")


def bound_diff(d: dict, sample: int) -> dict:
    """r11-189: exact per-list counts plus the first `sample` items of each list.

    The full lists can be tens of thousands of server ids (prod 2026-12-25: one
    cycle queued 84,537 events for one perspective), and the only consumer, the
    trust-diff panel, renders the counts and the first 50 of each. Counts stay
    exact and the lists keep their sorted order; `truncated` says a list was cut."""
    out = dict(d)
    truncated = False
    for k in _DIFF_LISTS:
        full = d.get(k) or []
        out[k + "_count"] = len(full)
        if len(full) > sample:
            truncated = True
        out[k] = full[:sample]
    out["sample"] = sample
    out["truncated"] = truncated
    return out


@router.get("/perspectives/{perspective_id}/diff")
def get_diff(perspective_id: str,
             sample: int = Query(DIFF_SAMPLE_DEFAULT, ge=0, le=DIFF_SAMPLE_MAX),
             db: Session = Depends(get_session),
             principal: Principal = Depends(get_principal)) -> dict:
    """Read-only: a GET must NEVER write (council 2026-07-03 -- the v1.1 route
    queued PerspectiveEvent rows on every click: write amplification from
    public reads + unbounded table growth). Event queueing stays available to
    explicit callers (the living-perspectives cron calls diff_perspective
    directly with queue_events=True, unbounded). The response is bounded:
    <list>_count is exact, <list> holds at most `sample` items (r11-189)."""
    try:
        d = diff_perspective(db, perspective_id, queue_events=False)
    except ValueError:
        raise HTTPException(status_code=404, detail="Perspective not found")
    return bound_diff(d, sample)


@router.get("/perspectives/{perspective_id}/events")
def get_events(perspective_id: str, db: Session = Depends(get_session),
               principal: Principal = Depends(get_principal)) -> dict:
    rows = db.execute(
        select(PerspectiveEvent)
        .where(PerspectiveEvent.perspective_id == perspective_id)
        .order_by(PerspectiveEvent.created_at.desc()).limit(200)
    ).scalars()
    return {"events": [{
        "id": e.id, "server_id": e.server_id, "change_type": e.change_type,
        "old_tier": e.old_tier, "new_tier": e.new_tier,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    } for e in rows]}


if __name__ == "__main__":
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry as R
    from perspective_model import create_perspective
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([R(server_id="s1", risk_tier="HIGH", verdict="HIGH", registry_source="github"),
               R(server_id="s2", risk_tier="HIGH", verdict="HIGH", registry_source="npm")])
    s.commit()
    p = create_perspective(s, "highs", {"risk_tier": ["HIGH"]}, "admin_1")

    snapshot_perspective(s, p.id)
    # simulate one tier change (s1 leaves the HIGH view) and one departure (s2 deleted)
    s1 = s.get(R, "s1"); s1.risk_tier = "MEDIUM"
    s.delete(s.get(R, "s2"))
    s.commit()
    d = diff_perspective(s, p.id)
    assert d["left"] == ["s1", "s2"], d   # both left the HIGH membership
    events = s.execute(select(PerspectiveEvent)).scalars().all()
    assert len(events) == 2 and all(e.change_type == "left" for e in events)

    # tier change WITHIN the view: widen the filter, re-snapshot, then change tier
    from perspective_model import update_perspective
    update_perspective(s, p.id, facet_filters={"risk_tier": ["HIGH", "MEDIUM"]})
    snapshot_perspective(s, p.id)
    s1.risk_tier = "HIGH"; s.commit()
    d2 = diff_perspective(s, p.id)
    assert d2["tier_changed"] == [{"server_id": "s1", "old": "MEDIUM", "new": "HIGH"}]
    print("PASS")
