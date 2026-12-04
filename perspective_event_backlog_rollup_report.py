# deps: sqlalchemy
"""perspective_event_backlog_rollup_report.py -- unseen tier-change backlog rollup.

Read-only rollup over the APP plane (perspectives, perspective_events) through the
app.db SQLAlchemy session: how large the UNREAD tier-change queue is per saved
view (perspective), which servers are drifting, and which tier transitions are
driving the backlog. No DB writes, no network, no file writes -- the report goes
to stdout.

Interfaces:
    build_backlog(as_of: datetime | None = None, db: Session | None = None) -> dict
    transitions_by_tier(as_of: datetime | None = None, db: Session | None = None) -> list[dict]
    render_text(result: dict) -> str

`build_backlog` returns:
    {"perspectives": [{"perspective_id", "name", "unseen_events", "unseen_servers",
                       "oldest_unseen_at", "newest_unseen_at",
                       "top_transitions": [{"old_tier", "new_tier", "count"}]}],
     "total_unseen", "perspectives_with_backlog", "generated_at"}

Only events that are NOT seen (the unread queue) are counted. A tier transition
is an event with both old_tier and new_tier present and different.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent

REPORT_VERSION = "perspective-event-backlog-rollup/1"
MAX_TOP_TRANSITIONS = 5

# Test-only session override (installed by the __main__ self-test). The real
# data path is app.db.get_session.
_session_override = None


def set_session_override(factory) -> None:
    """Install a session factory (test hook); None restores the app session."""
    global _session_override
    _session_override = factory


@contextmanager
def _session_scope() -> Iterator[Session]:
    """Yield a session from the app data layer (or the test override)."""
    if _session_override is not None:
        db = _session_override()
        try:
            yield db
        finally:
            db.close()
        return
    gen = get_session()
    db = next(gen)
    try:
        yield db
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def _as_naive(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise a cutoff datetime to naive UTC (the column is naive UTC)."""
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise TypeError("as_of must be a datetime")
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


def _tier(value: Optional[str]) -> str:
    return str(value).strip() if value is not None else ""


def _transition(old_tier: Optional[str], new_tier: Optional[str]) -> Optional[Tuple[str, str]]:
    """(old, new) when the event is a tier change, else None."""
    old = _tier(old_tier)
    new = _tier(new_tier)
    if not old or not new or old == new:
        return None
    return (old, new)


def _unseen_rows(db: Session, as_of: Optional[datetime]) -> List[Tuple[Any, Optional[str]]]:
    """Unseen perspective_events LEFT JOINed to perspective names."""
    stmt = (
        select(PerspectiveEvent, Perspective.name)
        .outerjoin(Perspective, Perspective.id == PerspectiveEvent.perspective_id)
        .where(or_(PerspectiveEvent.seen.is_(False), PerspectiveEvent.seen.is_(None)))
    )
    cutoff = _as_naive(as_of)
    if cutoff is not None:
        stmt = stmt.where(PerspectiveEvent.created_at <= cutoff)
    return list(db.execute(stmt).all())


def _build(as_of: Optional[datetime], db: Session) -> Dict[str, Any]:
    buckets: Dict[str, Dict[str, Any]] = {}
    total = 0
    for event, name in _unseen_rows(db, as_of):
        pid = str(getattr(event, "perspective_id", "") or "")
        bucket = buckets.setdefault(pid, {
            "perspective_id": pid,
            "name": str(name or ""),
            "unseen_events": 0,
            "servers": set(),
            "oldest": None,
            "newest": None,
            "transitions": {},
        })
        if not bucket["name"] and name:
            bucket["name"] = str(name)
        bucket["unseen_events"] += 1
        bucket["servers"].add(str(getattr(event, "server_id", "") or ""))
        created = getattr(event, "created_at", None)
        if isinstance(created, datetime):
            if bucket["oldest"] is None or created < bucket["oldest"]:
                bucket["oldest"] = created
            if bucket["newest"] is None or created > bucket["newest"]:
                bucket["newest"] = created
        tr = _transition(getattr(event, "old_tier", None), getattr(event, "new_tier", None))
        if tr is not None:
            bucket["transitions"][tr] = bucket["transitions"].get(tr, 0) + 1
        total += 1

    perspectives: List[Dict[str, Any]] = []
    for pid in sorted(buckets, key=lambda p: (-buckets[p]["unseen_events"], p)):
        bucket = buckets[pid]
        transitions = [
            {"old_tier": old, "new_tier": new, "count": count}
            for (old, new), count in sorted(
                bucket["transitions"].items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
        ][:MAX_TOP_TRANSITIONS]
        perspectives.append({
            "perspective_id": pid,
            "name": bucket["name"],
            "unseen_events": bucket["unseen_events"],
            "unseen_servers": len(bucket["servers"]),
            "oldest_unseen_at": _iso(bucket["oldest"]),
            "newest_unseen_at": _iso(bucket["newest"]),
            "top_transitions": transitions,
        })

    return {
        "report_version": REPORT_VERSION,
        "perspectives": perspectives,
        "total_unseen": total,
        "perspectives_with_backlog": len(perspectives),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def build_backlog(as_of: Optional[datetime] = None, db: Optional[Session] = None) -> Dict[str, Any]:
    """Roll the unseen tier-change backlog per perspective."""
    if db is not None:
        return _build(as_of, db)
    with _session_scope() as session:
        return _build(as_of, session)


def transitions_by_tier(as_of: Optional[datetime] = None,
                        db: Optional[Session] = None) -> List[Dict[str, Any]]:
    """Tier transitions across all perspectives (unseen events only)."""
    def _collect(session: Session) -> List[Dict[str, Any]]:
        counts: Dict[Tuple[str, str], int] = {}
        for event, _name in _unseen_rows(session, as_of):
            tr = _transition(getattr(event, "old_tier", None),
                             getattr(event, "new_tier", None))
            if tr is None:
                continue
            counts[tr] = counts.get(tr, 0) + 1
        return [
            {"old_tier": old, "new_tier": new, "count": count}
            for (old, new), count in sorted(
                counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
        ]

    if db is not None:
        return _collect(db)
    with _session_scope() as session:
        return _collect(session)


def _ascii(value: Any) -> str:
    return str(value).encode("ascii", "replace").decode("ascii")


def render_text(result: Dict[str, Any]) -> str:
    """Deterministic, sorted, ASCII-only report text."""
    data = result or {}
    perspectives = list(data.get("perspectives") or [])
    lines = [
        "perspective event backlog rollup",
        f"generated_at: {_ascii(data.get('generated_at') or '')}",
        f"total_unseen: {int(data.get('total_unseen') or 0)}",
        f"perspectives_with_backlog: {int(data.get('perspectives_with_backlog') or 0)}",
    ]
    for row in perspectives:
        lines.append(
            f"- {_ascii(row.get('perspective_id'))} ({_ascii(row.get('name'))}): "
            f"unseen_events={int(row.get('unseen_events') or 0)} "
            f"unseen_servers={int(row.get('unseen_servers') or 0)} "
            f"oldest_unseen_at={_ascii(row.get('oldest_unseen_at') or '')} "
            f"newest_unseen_at={_ascii(row.get('newest_unseen_at') or '')}"
        )
        transitions = list(row.get("top_transitions") or [])
        if transitions:
            for tr in transitions:
                lines.append(
                    f"    transition: {_ascii(tr.get('old_tier'))} -> "
                    f"{_ascii(tr.get('new_tier'))} = {int(tr.get('count') or 0)}"
                )
        else:
            lines.append("    transitions: none")
    if not perspectives:
        lines.append("no unseen perspective events")
    return "\n".join(lines)


def main() -> int:
    """Print the rendered backlog report plus the same dict as JSON."""
    result = build_backlog()
    print(render_text(result))
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    from datetime import datetime as _dt

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TS()
    s.add(Perspective(id="p1", name="Alpha View", facet_filters={}, created_by="tester"))
    s.add(Perspective(id="p2", name="Beta View", facet_filters={}, created_by="tester"))
    s.add(PerspectiveEvent(id=1, perspective_id="p1", server_id="srv1",
                            change_type="tier_changed", old_tier="overall_risk",
                            new_tier="exploit_surface", seen=False,
                            created_at=_dt(2026, 11, 1, 0, 0, 0)))
    s.add(PerspectiveEvent(id=2, perspective_id="p1", server_id="srv2",
                            change_type="tier_changed", old_tier="exploit_surface",
                            new_tier="overall_risk", seen=False,
                            created_at=_dt(2026, 11, 2, 0, 0, 0)))
    s.add(PerspectiveEvent(id=3, perspective_id="p1", server_id="srv3",
                            change_type="entered", old_tier=None,
                            new_tier="overall_risk", seen=False,
                            created_at=_dt(2026, 11, 3, 0, 0, 0)))
    s.add(PerspectiveEvent(id=4, perspective_id="p2", server_id="srv4",
                            change_type="tier_changed", old_tier="overall_risk",
                            new_tier="exploit_surface", seen=True,
                            created_at=_dt(2026, 11, 4, 0, 0, 0)))
    s.add(PerspectiveEvent(id=5, perspective_id="p2", server_id="srv5",
                            change_type="tier_changed", old_tier="overall_risk",
                            new_tier="overall_risk", seen=True,
                            created_at=_dt(2026, 11, 5, 0, 0, 0)))
    s.commit()
    s.close()

    set_session_override(TS)
    try:
        result = build_backlog()
        assert result["total_unseen"] == 3, result
        assert result["perspectives_with_backlog"] == 1, result
        assert len(result["perspectives"]) == 1, result
        p = result["perspectives"][0]
        assert p["perspective_id"] == "p1", p
        assert p["name"] == "Alpha View", p
        assert p["unseen_events"] == 3, p
        assert p["unseen_servers"] == 3, p
        assert p["oldest_unseen_at"] == "2026-11-01T00:00:00", p
        assert p["newest_unseen_at"] == "2026-11-03T00:00:00", p
        assert len(p["top_transitions"]) == 2, p

        # seen events are excluded from the backlog
        assert all(row["perspective_id"] != "p2" for row in result["perspectives"]), result

        transitions = transitions_by_tier()
        assert len(transitions) == 2, transitions
        assert {"old_tier": "overall_risk", "new_tier": "exploit_surface",
                "count": 1} in transitions, transitions
        assert {"old_tier": "exploit_surface", "new_tier": "overall_risk",
                "count": 1} in transitions, transitions

        text = render_text(result)
        assert isinstance(text, str) and text, text
        assert "unseen" in text, text
        assert text.isascii(), text
        assert render_text(result) == text, "render must be deterministic"

        # as_of cutoff drops everything newer
        empty = build_backlog(as_of=_dt(2025, 1, 1))
        assert empty["total_unseen"] == 0, empty
        assert empty["perspectives"] == [], empty

        # explicit session argument path
        db = TS()
        direct = build_backlog(db=db)
        assert direct["total_unseen"] == 3, direct
        db.close()
    finally:
        set_session_override(None)

    print("PASS")
