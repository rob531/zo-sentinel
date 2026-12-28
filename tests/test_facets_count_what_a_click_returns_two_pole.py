"""The facet universe counts what clicking a value returns (r11-311).

/api/facets and an unfiltered perspective serve facet_enum_service.compute_facets. A filtered
perspective counts servers (compile_filters' r11-245 not-alias predicate), so clicking a value
of the universe returns that view's total -- but compute_facets counted every directory
LISTING (aliases included) for risk_tier / verdict / registry_source / trust_band, and raw
SCORE ROWS for the axis facets (scores of servers with no registry row and of alias listings
counted). The button promised more than the
click returned.

Pole A (fix): for every value of every registry, trust_band and axis facet in the universe,
(and has_known_cve: vuln_facet_extension counted distinct vuln_link ids, aliases and ids with
no registry row included, and every listing minus that) count == total of the filtered view
{group: [value]}; IDENTITY_RESOLVE=0 restores per listing
on both sides. Pole B (origin/main): RED.
"""
import pytest
from sqlalchemy import and_, create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base, McpLlmAxisScore as A, McpServerRegistry as R, ServerIdentity, VulnLink
import facet_enum_service as F
import perspective_query_api as PQ
import vuln_facet_extension as V

MV = "v9"


@pytest.fixture
def s(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.setattr(F, "serving_model_allowlist", lambda: None)
    monkeypatch.setattr(V, "kill_switch_on", lambda: True)     # has_known_cve on, both sides
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    for sid, tier, src, ts in (("canon", "MEDIUM", "glama", 10.0), ("alias", "CRITICAL", "npm", 95.0),
                               ("alias2", "CRITICAL", "glama", 60.0), ("plain", "HIGH", "github", 40.0)):
        db.add(R(server_id=sid, name=sid, registry_source=src, risk_tier=tier, verdict=tier,
                 trust_score=ts, scan_count=1))
    for sid, c in (("canon", "canon"), ("alias", "canon"), ("alias2", "canon"), ("plain", "plain")):
        db.add(ServerIdentity(server_id=sid, base_key=sid, identity_key=sid, identity_class="x",
                              canonical_server_id=c, rule="t"))
    n = 0
    for sid, axis, label in (("canon", "auth_strength", "WEAK"), ("alias", "auth_strength", "WEAK"),
                             ("plain", "auth_strength", "STRONG"),
                             ("ghost", "auth_strength", "WEAK"),          # no registry row
                             ("plain", "exploit_surface", "HIGH")):
        n += 1
        db.add(A(id=n, server_id=sid, axis_name=axis, label=label, model_version=MV))
    for i, sid in enumerate(("alias", "plain", "ghost")):                 # alias + no-registry ids
        db.add(VulnLink(advisory_id="GHSA-%d" % i, server_id=sid, match_basis="repo_exact",
                        match_value=sid, match_confidence=1.0))
    db.commit()
    return db


def _clicked(db, group, value):
    bounds = PQ._trust_bounds(db)
    preds = PQ.compile_filters({group: [value]}, MV, trust_bounds=bounds)
    return db.execute(select(func.count()).select_from(R).where(and_(*preds))).scalar_one()


def _mismatches(db):
    f = F.compute_facets(db)
    groups = [g for g in f if g in F.REGISTRY_FACETS or g in ("trust_band", "has_known_cve")
              or g.startswith("axis:")]
    assert set(F.REGISTRY_FACETS) <= set(groups) and {"axis:auth_strength", "has_known_cve"} <= set(groups)
    return [(g, d["value"], d["count"], _clicked(db, g, d["value"]))
            for g in groups for d in f[g] if d["count"] != _clicked(db, g, d["value"])]


def test_every_value_counts_what_its_click_returns(s):
    assert _mismatches(s) == []


def test_alias_listings_not_counted(s):
    f = F.compute_facets(s)
    assert {d["value"]: d["count"] for d in f["risk_tier"]} == {"MEDIUM": 1, "HIGH": 1}
    assert {d["value"]: d["count"] for d in f["registry_source"]} == {"glama": 1, "github": 1}
    assert sum(d["count"] for d in f["trust_band"]) == 2


def test_axis_counts_registry_servers_once(s):
    f = F.compute_facets(s)
    assert {d["value"]: d["count"] for d in f["axis:auth_strength"]} == {"WEAK": 1, "STRONG": 1}
    assert f["axis:exploit_surface"] == [{"value": "HIGH", "count": 1}]


def test_known_cve_counts_registry_servers(s):
    f = F.compute_facets(s)
    assert {d["value"]: d["count"] for d in f["has_known_cve"]} == {"true": 1, "false": 1}


def test_kill_switch_per_listing_both_sides(s, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    f = F.compute_facets(s)
    assert {d["value"]: d["count"] for d in f["risk_tier"]} == {"MEDIUM": 1, "HIGH": 1, "CRITICAL": 2}
    assert _mismatches(s) == []
