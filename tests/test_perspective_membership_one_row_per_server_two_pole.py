"""Perspective membership counts servers, not directory listings (r11-245).

compile_filters keyed every filtered perspective on the LISTING's own registry row, so an
alias listing (server_identity.canonical_server_id <> server_id) sat in the view by its own
stored tier while its public page shows the canonical's assessment, and each alias of a
listed server was counted again. Prod 2026-12-26 (read-only, origin/main e055ac44,
D:/zo/runs/r11_245/): 12,228 alias listings stored HIGH/CRITICAL, 50/300 sampled render a
lower tier; "High & Critical risk" total 149,009 -> 137,659 with aliases excluded. Same rule
as /servers (r11-210 #19490).

Pole A (fix): a filtered view's count, page, conditional facet counts and trust-diff
membership exclude alias listings; a trust-diff over a pre-fix snapshot does not queue
"left" for an alias. IDENTITY_RESOLVE=0 restores per-listing. Pole B (origin/main): RED.
"""
import pytest
from sqlalchemy import create_engine, func, select, and_
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base, McpServerRegistry as R, ServerIdentity, PerspectiveSnapshot
import perspective_query_api as PQ
import perspective_diff_service as PD


@pytest.fixture(autouse=True)
def _hidden_pool_known(monkeypatch):
    """r11-319: trust-diff needs the hidden pool set; known and empty here (no pool rows)."""
    import perspective_query_api as PQ
    if hasattr(PQ, "_HIDDEN_POOL_IDS"):
        monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: frozenset())


@pytest.fixture
def s(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    for sid, tier in (("canon", "MEDIUM"), ("alias", "CRITICAL"), ("plain", "HIGH")):
        db.add(R(server_id=sid, name=sid, registry_source="x", risk_tier=tier, verdict=tier, scan_count=1))
    for sid, c in (("canon", "canon"), ("alias", "canon"), ("plain", "plain")):
        db.add(ServerIdentity(server_id=sid, base_key=sid, identity_key=sid, identity_class="x",
                              canonical_server_id=c, rule="t"))
    db.commit()
    return db


HC = {"risk_tier": ["HIGH", "CRITICAL"]}


def _total(db, f):
    return db.execute(select(func.count()).select_from(R).where(and_(*PQ.compile_filters(f, None)))).scalar_one()


def test_alias_not_a_member(s):
    assert _total(s, HC) == 1
    assert set(PQ.query_membership(s, HC)) == {"plain"}
    servers, total, fc = PQ.query_perspective_servers(s, HC)
    assert total == 1 and [r["server_id"] for r in servers] == ["plain"]
    # exclude-own-group facet counts are servers too: the alias's CRITICAL is not counted
    assert {d["value"]: d["count"] for d in fc["risk_tier"]} == {"MEDIUM": 1, "HIGH": 1}


def test_kill_switch_per_listing(s, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert _total(s, HC) == 2


def test_empty_selection_unchanged(s):
    assert PQ.compile_filters({}, None) == []


def test_prefix_snapshot_alias_not_left(s):
    from perspective_model import create_perspective
    p = create_perspective(s, "hc", HC, "admin")
    s.add(PerspectiveSnapshot(perspective_id=p.id, membership={"plain": "HIGH", "alias": "CRITICAL"}))
    s.commit()
    d = PD.diff_perspective(s, p.id, queue_events=False)
    assert d["left"] == [] and d["entered"] == []
    # a genuine departure (a non-alias server that left the view) is still reported
    s.get(R, "plain").risk_tier = "LOW"; s.commit()
    assert PD.diff_perspective(s, p.id, queue_events=False)["left"] == ["plain"]
