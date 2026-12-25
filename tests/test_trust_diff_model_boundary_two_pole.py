"""r11-166 two-pole: a trust-diff must not alert on a global model_version flip.

Axis facets resolve against ONE global model_version (newest scored_at row anywhere),
which flips with whichever scoring batch wrote last. Prod 12-22..12-25: v3.4 -> v3.0 ->
v3.4, and each cycle queued ~230-260k entered/left perspective_events for servers that
changed nothing (4.5M unseen). The diff now compares the prior snapshot against live
membership under the model the snapshot was taken with.

Pole A (this file on the fix): a pure model flip queues 0 events; a real same-model
change still queues its event; no flip -> identical to before.
Pole B (swap in main's perspective_diff_service.py): the pure-flip and real-change tests
fail (s1 'left' / s2 'entered' for nothing); the no-flip and registry-only tests pass on
both (behaviour unchanged where no model flip is involved).
"""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base
    import app.models  # noqa: F401  (register tables)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


T0 = datetime(2026, 12, 22, 10, 0, 0)
_ids = iter(range(1, 10_000))


def _server(db, sid, tier="HIGH"):
    from app.models import McpServerRegistry
    db.add(McpServerRegistry(server_id=sid, risk_tier=tier))


def _score(db, sid, label, mv, at, axis="overall_risk"):
    from app.models import McpLlmAxisScore
    db.add(McpLlmAxisScore(id=next(_ids), server_id=sid, axis_name=axis, label=label,
                           model_version=mv, scored_at=at))


def _perspective(db, filters=None):
    from app.models import Perspective
    p = Perspective(id="p1", name="High risk", description="", created_by="t",
                    facet_filters=filters or {"axis:overall_risk": ["HIGH", "CRITICAL"]})
    db.add(p)
    db.commit()
    return p


def _snapshot_at(db, at):
    import perspective_diff_service as pds
    from app.models import PerspectiveSnapshot
    snap = pds.snapshot_perspective(db, "p1")
    snap.taken_at = at
    db.commit()
    return snap


def _events(db):
    from app.models import PerspectiveEvent
    return [(e.server_id, e.change_type) for e in db.query(PerspectiveEvent).all()]


def _seed_two_models(db):
    # s1 HIGH under v3.0 / MEDIUM under v3.4; s2 MEDIUM under v3.0 / HIGH under v3.4;
    # s3 HIGH under both. Nothing about any server changes after the snapshot.
    for sid in ("s1", "s2", "s3"):
        _server(db, sid)
    _score(db, "s1", "HIGH", "v3.0", T0 - timedelta(days=5))
    _score(db, "s2", "MEDIUM", "v3.0", T0 - timedelta(days=5))
    _score(db, "s3", "HIGH", "v3.0", T0 - timedelta(days=5))
    _score(db, "s1", "MEDIUM", "v3.4", T0 - timedelta(days=6))
    _score(db, "s2", "HIGH", "v3.4", T0 - timedelta(days=6))
    _score(db, "s3", "HIGH", "v3.4", T0 - timedelta(days=6))
    db.commit()


def test_pure_model_flip_queues_no_events(db):
    """Snapshot under v3.0 (newest row v3.0); then a v3.4 batch writes last -> global
    mv flips. Old code: s1 'left', s2 'entered'. Fix: 0 events."""
    import perspective_diff_service as pds
    _seed_two_models(db)
    _perspective(db)
    snap = _snapshot_at(db, T0)
    assert set(snap.membership) == {"s1", "s3"}
    # a v3.4 batch rescoring an unrelated server becomes the newest row -> flip
    _server(db, "s9", "LOW")
    _score(db, "s9", "LOW", "v3.4", T0 + timedelta(hours=6))
    db.commit()
    d = pds.diff_perspective(db, "p1", queue_events=True)
    assert d["entered"] == [] and d["left"] == [], d
    assert _events(db) == []
    assert d["model_boundary"]["prior_model"] == "v3.0"
    assert d["model_boundary"]["current_model"] == "v3.4"


def test_real_change_across_flip_still_alerts(db):
    """A server that genuinely changes under the snapshot's model still alerts."""
    import perspective_diff_service as pds
    from app.models import McpLlmAxisScore
    _seed_two_models(db)
    _perspective(db)
    _snapshot_at(db, T0)
    # s3 really drops to LOW under v3.0 (same model as the snapshot) ...
    row = db.query(McpLlmAxisScore).filter_by(server_id="s3", model_version="v3.0").one()
    row.label = "LOW"
    # ... and then the v3.4 flip happens
    _server(db, "s9", "LOW")
    _score(db, "s9", "LOW", "v3.4", T0 + timedelta(hours=6))
    db.commit()
    d = pds.diff_perspective(db, "p1", queue_events=True)
    assert d["left"] == ["s3"] and d["entered"] == [], d
    assert _events(db) == [("s3", "left")]


def test_no_flip_is_unchanged(db):
    """Same model before and after: behaves exactly as before (no boundary)."""
    import perspective_diff_service as pds
    from app.models import McpLlmAxisScore
    _seed_two_models(db)
    _perspective(db)
    _snapshot_at(db, T0)
    row = db.query(McpLlmAxisScore).filter_by(server_id="s2", model_version="v3.0").one()
    row.label = "CRITICAL"
    _score(db, "s3", "HIGH", "v3.0", T0 + timedelta(hours=1), axis="auth_strength")
    db.commit()
    d = pds.diff_perspective(db, "p1", queue_events=True)
    assert d.get("model_boundary") is None
    assert d["entered"] == ["s2"] and d["left"] == [], d
    assert _events(db) == [("s2", "entered")]


def test_registry_only_perspective_never_pinned(db):
    """A perspective with no axis facet does not depend on model_version at all."""
    import perspective_diff_service as pds
    _seed_two_models(db)
    _perspective(db, filters={"risk_tier": ["HIGH"]})
    _snapshot_at(db, T0)
    _server(db, "s9", "HIGH")
    _score(db, "s9", "LOW", "v3.4", T0 + timedelta(hours=6))
    db.commit()
    d = pds.diff_perspective(db, "p1", queue_events=True)
    assert d.get("model_boundary") is None
    assert d["entered"] == ["s9"], d


def test_as_of_picks_model_at_that_time(db):
    from facet_enum_service import latest_global_model_version
    from datetime import timezone
    _seed_two_models(db)
    _score(db, "s1", "HIGH", "v3.4", T0 + timedelta(hours=6), axis="auth_strength")
    db.commit()
    assert latest_global_model_version(db) == "v3.4"
    assert latest_global_model_version(db, as_of=T0) == "v3.0"
    # tz-aware as_of (snapshot_perspective writes datetime.now(timezone.utc))
    assert latest_global_model_version(db, as_of=T0.replace(tzinfo=timezone.utc)) == "v3.0"
    assert latest_global_model_version(db, as_of=T0 - timedelta(days=30)) is None
