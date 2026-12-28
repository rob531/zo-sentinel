"""Label views and label counts leave hidden pool listings out (r11-315).

A held-back agent-payments listing (served_tier.is_hidden) has its tier, verdict, trust score
and axis labels withheld on every per-server surface: a perspective row says tier_withheld.
The registry still holds the stale labels, and compile_filters / conditional_facet_counts /
compute_facets read them. {risk_tier: [CRITICAL]} returned and counted hidden pool members,
so the filter (and the facet count) published the withheld label.

Pole A (fix): a view filtered on a label group (risk_tier, verdict, trust_band, axis:*) and a
count grouped by one leave hidden pool members out; a released (hybrid) pool member and a
_pool_sql superset-only match ("payment gateway", not held back) stay; a non-label view
(registry_source) still lists hidden members; every facet value still counts what its click
returns; an unknown or failing hidden-set read fails open (no text scan per statement).
Pole B (origin/main): RED.
"""
from datetime import datetime

import pytest
from sqlalchemy import and_, create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db as D
from app.models import Base, McpLlmAxisScore as A, McpServerRegistry as R
import facet_enum_service as F
import perspective_query_api as PQ

MV = "v9"
HYBRID = "v6c_x402_hybrid"

# sid, name, tier, source, trust, served model
ROWS = (
    ("px", "x402 pay agent", "CRITICAL", "glama", 90.0, MV),     # hidden pool
    ("rel", "x402 released agent", "HIGH", "glama", 70.0, HYBRID),  # released pool (hybrid)
    ("gw", "payment gateway", "CRITICAL", "npm", 80.0, MV),      # superset only, not held back
    ("plain", "plain server", "LOW", "glama", 10.0, MV),
)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    monkeypatch.setattr(F, "serving_model_allowlist", lambda: None)
    import serving_model_allowlist as SMA
    monkeypatch.setattr(SMA, "serving_model_allowlist", lambda: None)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    s = S()
    n = 0
    for sid, name, tier, src, ts, mv in ROWS:
        s.add(R(server_id=sid, name=name, registry_source=src, risk_tier=tier, verdict=tier,
                trust_score=ts, scan_count=1))
        n += 1      # every server holds a label at the global model MV ...
        s.add(A(id=n, server_id=sid, axis_name="overall_risk", label=tier, model_version=MV,
                scored_at=datetime(2026, 12, 3 if sid == "plain" else 1)))
        if mv != MV:  # ... and rel's page serves its newer hybrid score (released)
            n += 1
            s.add(A(id=n, server_id=sid, axis_name="overall_risk", label=tier, model_version=mv,
                    scored_at=datetime(2026, 12, 2)))
    s.commit()
    monkeypatch.setattr(D, "SessionLocal", S)
    monkeypatch.setattr(PQ, "SessionLocal", S)
    if hasattr(PQ, "_HIDDEN_POOL_IDS"):
        monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", PQ._compute_hidden_pool_ids)
    return s


def _view(db, filters):
    preds = PQ.compile_filters(filters, MV, trust_bounds=PQ._trust_bounds(db))
    q = select(R.server_id)
    if preds:
        q = q.where(and_(*preds))
    return {sid for (sid,) in db.execute(q)}


def test_hidden_pool_set_is_exact(db):
    assert PQ._compute_hidden_pool_ids() == frozenset({"px"})


@pytest.mark.parametrize("filters", [{"risk_tier": ["CRITICAL"]}, {"verdict": ["CRITICAL"]},
                                     {"axis:overall_risk": ["CRITICAL"]},
                                     {"trust_band": ["75-100%"]}])
def test_label_view_leaves_hidden_out(db, filters):
    got = _view(db, filters)
    assert "px" not in got, (filters, got)
    assert "gw" in got, (filters, got)          # superset-only match is an ordinary server


def test_released_pool_member_stays(db):
    assert "rel" in _view(db, {"risk_tier": ["HIGH"]})


def test_non_label_view_still_lists_hidden(db):
    assert "px" in _view(db, {"registry_source": ["glama"]})


def test_universe_label_counts_leave_hidden_out(db):
    f = F.compute_facets(db)
    tiers = {d["value"]: d["count"] for d in f["risk_tier"]}
    assert tiers == {"CRITICAL": 1, "HIGH": 1, "LOW": 1}, tiers
    assert {d["value"]: d["count"] for d in f["axis:overall_risk"]}.get("CRITICAL") == 1
    assert {d["value"]: d["count"] for d in f["registry_source"]}["glama"] == 3   # px still listed


def test_conditional_label_counts_leave_hidden_out(db):
    c = PQ.conditional_facet_counts(db, {"registry_source": ["glama"]}, MV, PQ._trust_bounds(db))
    tiers = {d["value"]: d["count"] for d in c["risk_tier"]}
    assert "CRITICAL" not in tiers, tiers          # px's withheld label, under a glama view
    assert {d["value"]: d["count"] for d in c["axis:overall_risk"]}.get("CRITICAL") is None


def test_every_value_counts_what_its_click_returns(db):
    f = F.compute_facets(db)
    bad = []
    for g in ("risk_tier", "verdict", "registry_source", "trust_band", "axis:overall_risk"):
        for d in f.get(g, []):
            if d["count"] != len(_view(db, {g: [d["value"]]})):
                bad.append((g, d))
    assert bad == []


def test_unknown_hidden_set_fails_open_without_a_text_scan(db, monkeypatch):
    # glide tie-break B: a cold or failed read adds no predicate (no 5x _pool_sql scan on
    # every statement); the view is as stored until the off-request read lands.
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: None)
    assert PQ._hidden_pool_pred() is None
    assert {"px", "gw"} <= _view(db, {"risk_tier": ["CRITICAL"]})


def test_failing_hidden_read_fails_open(db, monkeypatch):
    def boom():
        raise RuntimeError("read failed")
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", boom)
    assert PQ._hidden_pool_pred() is None


def test_hidden_read_never_blocks_a_request():
    assert PQ._HIDDEN_POOL_IDS.first_wait == 0


def test_page_rows_and_total_leave_hidden_out(db):
    servers, total, fc = PQ.query_perspective_servers(db, {"risk_tier": ["CRITICAL"]})
    assert total == 1 and [r["server_id"] for r in servers] == ["gw"]
    assert {d["value"]: d["count"] for d in fc["risk_tier"]}.get("CRITICAL") == 1


def test_no_hidden_listings_no_predicate(db, monkeypatch):
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get", lambda: frozenset())
    assert PQ._hidden_pool_pred() is None


def test_bind_cap_fails_open(db, monkeypatch):
    monkeypatch.setattr(PQ._HIDDEN_POOL_IDS, "get",
                        lambda: frozenset("h%d" % i for i in range(PQ._HIDDEN_POOL_BIND_CAP + 1)))
    assert PQ._hidden_pool_pred() is None


def test_non_label_count_agrees_with_click_under_label_filter(db):
    c = PQ.conditional_facet_counts(db, {"risk_tier": ["CRITICAL"]}, MV, PQ._trust_bounds(db))
    for d in c["registry_source"]:
        assert d["count"] == len(_view(db, {"risk_tier": ["CRITICAL"], "registry_source": [d["value"]]}))
