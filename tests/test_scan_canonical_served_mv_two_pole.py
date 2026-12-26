"""r11-226: /api/scan answers with the canonical's assessment under its SERVED model version.

Prod 2026-12-26 (read-only, one-entry configs {name: {url}} vs the public page of the same server):
- The candidate match takes the first listing whose identity keys match, with no order, so a repo
  listed by several directories resolved to an arbitrary listing. 13 of 30 sampled alias listings
  were scanned with a tier that contradicts the server's page (6 HIGH/CRITICAL served lower, e.g.
  a CRITICAL server scanned as UNASSESSED).
- The axes were read at the ONE newest model version across the whole score table (v3.4), which is
  the served model for only 34 of 200 scored servers; the rest scanned with no axes or another
  model's stale labels.

Pole A (fix): an alias listing scans as its canonical (server_id = canonical, matched_server_id =
the listing), axes are the server's served model version's, a plain server is unchanged apart from
that, and IDENTITY_RESOLVE=0 fails open to the matched row. Pole B (origin/main): RED.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import json
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import config_scan_api as scan
import vuln_exposure_api
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity, VulnAdvisory, VulnLink

OLD_MV, NEW_MV = "v3.4_old", "v5_new"


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_MODEL_ALLOWLIST", raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


_n = [0]


def _axis(db, sid, ax, label, mv, day):
    _n[0] += 1
    db.add(McpLlmAxisScore(id=_n[0], server_id=sid, axis_name=ax, model_version=mv, label=label,
                           label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                           escalated=False, scored_at=datetime(2026, 12, day)))


def _ident(db, sid, canon):
    db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                          identity_class="merged", canonical_server_id=canon, rule="test"))


def _cfg(url):
    return json.dumps({"mcpServers": {"srv": {"url": url}}})


@pytest.fixture()
def alias_world(db):
    # The alias listing is inserted first, so the unordered candidate read finds it first.
    url = "https://github.com/acme/widget-mcp"
    db.add(McpServerRegistry(server_id="alias", name="widget-mcp", url=url + "/",
                             risk_tier="unassessed", verdict=None))
    db.add(McpServerRegistry(server_id="canon", name="widget-mcp", url=url,
                             risk_tier="CRITICAL", verdict="CRITICAL"))
    _axis(db, "canon", "overall_risk", "CRITICAL", NEW_MV, 20)
    _axis(db, "canon", "auth_strength", "WEAK", NEW_MV, 20)
    _ident(db, "alias", "canon")
    _ident(db, "canon", "canon")
    db.commit()
    return url


def test_alias_listing_scans_as_its_canonical(db, alias_world):
    r = scan.scan_config(db, _cfg(alias_world))["results"][0]
    assert r["status"] == "scored"
    assert r["server_id"] == "canon"
    assert r["risk_tier"] == "CRITICAL"
    assert r["axes"]["auth_strength"]["label"] == "WEAK"


def test_matched_listing_is_reported_when_it_is_an_alias(db, alias_world):
    r = scan.scan_config(db, _cfg(alias_world))["results"][0]
    assert r.get("matched_server_id") == "alias"


def test_worst_tier_counts_the_canonical(db, alias_world):
    assert scan.scan_config(db, _cfg(alias_world))["summary"]["worst_tier"] == "CRITICAL"


def test_identity_off_fails_open_to_the_matched_row(db, alias_world, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    r = scan.scan_config(db, _cfg(alias_world))["results"][0]
    assert r["status"] == "scored"
    assert "matched_server_id" not in r
    assert r["server_id"] == "alias"          # the matched row itself, as before the fix


def test_canonical_missing_from_registry_fails_open(db):
    url = "https://github.com/acme/orphan-mcp"
    db.add(McpServerRegistry(server_id="orph", name="orphan-mcp", url=url,
                             risk_tier="LOW", verdict="LOW"))
    _ident(db, "orph", "gone")
    db.commit()
    r = scan.scan_config(db, _cfg(url))["results"][0]
    assert r["server_id"] == "orph" and r["risk_tier"] == "LOW"
    assert "matched_server_id" not in r


@pytest.fixture()
def two_model_world(db):
    # "fresh" is served under NEW_MV; "elder" holds the global newest row under OLD_MV.
    db.add(McpServerRegistry(server_id="fresh", name="fresh-mcp",
                             url="https://github.com/acme/fresh-mcp", risk_tier="HIGH", verdict="HIGH"))
    db.add(McpServerRegistry(server_id="elder", name="elder-mcp",
                             url="https://github.com/acme/elder-mcp", risk_tier="LOW", verdict="LOW"))
    _axis(db, "fresh", "auth_strength", "STRONG", OLD_MV, 1)     # stale, superseded
    _axis(db, "fresh", "overall_risk", "HIGH", NEW_MV, 10)
    _axis(db, "fresh", "auth_strength", "WEAK", NEW_MV, 10)
    _axis(db, "elder", "overall_risk", "LOW", OLD_MV, 24)        # the global newest row
    _axis(db, "elder", "auth_strength", "STRONG", OLD_MV, 24)
    db.commit()


def test_axes_come_from_the_servers_served_model(db, two_model_world):
    r = scan.scan_config(db, _cfg("https://github.com/acme/fresh-mcp"))["results"][0]
    assert r["axes"]["auth_strength"]["label"] == "WEAK"
    assert r["axes"]["overall_risk"]["label"] == "HIGH"


def test_other_server_keeps_its_own_served_model(db, two_model_world):
    r = scan.scan_config(db, _cfg("https://github.com/acme/elder-mcp"))["results"][0]
    assert r["axes"]["auth_strength"]["label"] == "STRONG"
    assert "matched_server_id" not in r


def test_unknown_entry_still_unknown(db, two_model_world):
    r = scan.scan_config(db, _cfg("https://github.com/nobody/nothing-here"))["results"][0]
    assert r["status"] == "unknown"


def test_advisory_linked_to_the_matched_alias_is_kept(db, alias_world, monkeypatch):
    monkeypatch.setattr(vuln_exposure_api, "kill_switch_on", lambda: True)
    for adv, sid, sev in (("GHSA-alias-only", "alias", "HIGH"), ("GHSA-both", "alias", "LOW"),
                          ("GHSA-both", "canon", "LOW"), ("CVE-canon-only", "canon", "CRITICAL")):
        if db.get(VulnAdvisory, adv) is None:
            db.add(VulnAdvisory(id=adv, feed="ghsa", severity=sev, source_url="https://x/" + adv))
        db.add(VulnLink(advisory_id=adv, server_id=sid, match_basis="repo_exact",
                        match_value="github.com/acme/widget-mcp", match_confidence=1.0))
    db.commit()
    r = scan.scan_config(db, _cfg(alias_world))["results"][0]
    assert [v["id"] for v in r["vulns"]] == ["CVE-canon-only", "GHSA-alias-only", "GHSA-both"]


def test_held_back_pool_server_withholds_tier_and_axes(db):
    url = "https://github.com/acme/pay-mcp"
    db.add(McpServerRegistry(server_id="pool", name="pay-mcp", description="pay-per-call x402 tools",
                             url=url, risk_tier="CRITICAL", verdict="CRITICAL"))
    _axis(db, "pool", "overall_risk", "CRITICAL", NEW_MV, 20)
    _axis(db, "pool", "auth_strength", "WEAK", NEW_MV, 20)
    db.commit()
    out = scan.scan_config(db, _cfg(url))
    r = out["results"][0]
    assert r["status"] == "scored" and r["tier_withheld"] is True
    assert r["risk_tier"] is None and r["verdict"] is None and r["axes"] == {}
    assert out["summary"]["worst_tier"] is None


def test_hybrid_released_pool_server_is_shown(db):
    url = "https://github.com/acme/paid-mcp"
    db.add(McpServerRegistry(server_id="rel", name="paid-mcp", description="x402 paywall tools",
                             url=url, risk_tier="MEDIUM", verdict="MEDIUM"))
    _axis(db, "rel", "overall_risk", "MEDIUM", "v6c_x402_hybrid", 20)
    db.commit()
    r = scan.scan_config(db, _cfg(url))["results"][0]
    assert r["risk_tier"] == "MEDIUM" and "tier_withheld" not in r
    assert r["axes"]["overall_risk"]["label"] == "MEDIUM"
