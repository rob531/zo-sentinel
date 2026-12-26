"""Two-pole test: a server's advisories are read across ALL its listings (r11-222).

vuln_links is written per listing (osv_feed_ingestor links an advisory to whichever registry
row matched). /s/{alias} and /mcp resolve a listing to its canonical server, but
/api/servers/{id}/vulns, POST /scan (config_scan_api) and the UNRATED fault gate
(rating_view.confirmed_fault) read only the requested id. On prod (2026-12-26, vuln.enabled=1):
164 alias listings returned none of their canonical's advisories, and 67 aliases held links
their canonical lacked, so the canonical's own answer omitted them.

Pole A (this branch): canonical and alias both list the union, one entry per advisory
(strongest match wins), the alias answer names canonical_server_id, a missing
server_identity table or IDENTITY_RESOLVE=0 falls back to the requested id alone.
Pole B (origin/main): "gh" lists only GHSA-A, "gl" only GHSA-B -> FAIL; the fault gate
misses a CRITICAL linked to an alias -> FAIL.
"""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import vuln_exposure_api as V
from app import models as Mo
from app import rating_view as RV
from app.db import Base


def _seed(s, identity=True):
    for sid in ("gh", "gl", "z"):
        s.add(Mo.McpServerRegistry(server_id=sid, registry_source="glama", name=sid,
                                   url="https://" + sid, risk_tier="HIGH"))
    if identity:
        for sid, canon in [("gh", "gh"), ("gl", "gh"), ("z", "z")]:
            s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                    identity_class="merged" if canon == "gh" else "single",
                                    canonical_server_id=canon, rule="t"))
    for aid, sev in [("GHSA-A", "HIGH"), ("GHSA-B", "CRITICAL"), ("GHSA-S", "LOW"), ("GHSA-Z", "LOW")]:
        s.add(Mo.VulnAdvisory(id=aid, feed="ghsa", severity=sev, summary=aid,
                              source_url="https://github.com/advisories/" + aid))
    for aid, sid, conf in [("GHSA-A", "gh", 1.0), ("GHSA-B", "gl", 1.0),
                           ("GHSA-S", "gh", 0.5), ("GHSA-S", "gl", 1.0),   # shared: strongest wins
                           ("GHSA-Z", "z", 1.0)]:
        s.add(Mo.VulnLink(advisory_id=aid, server_id=sid, match_basis="repo_exact",
                          match_value="repo:" + sid, match_confidence=conf))
    s.commit()


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(V, "kill_switch_on", lambda: True)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    _seed(s)
    yield s
    s.close()


def _ids(r):
    return [v["id"] for v in r["vulns"]]


def test_canonical_lists_advisories_linked_to_its_alias(db):
    r = V.server_vulns(db, "gh")
    assert _ids(r) == ["GHSA-B", "GHSA-A", "GHSA-S"], r
    assert r["count"] == 3 and "canonical_server_id" not in r


def test_alias_lists_the_canonicals_advisories(db):
    r = V.server_vulns(db, "gl")
    assert _ids(r) == ["GHSA-B", "GHSA-A", "GHSA-S"], r
    assert r["server_id"] == "gl" and r["canonical_server_id"] == "gh"


def test_shared_advisory_once_strongest_match(db):
    s = [v for v in V.server_vulns(db, "gh")["vulns"] if v["id"] == "GHSA-S"]
    assert len(s) == 1 and s[0]["match_confidence"] == 1.0 and s[0]["match_value"] == "repo:gl"


def test_other_server_untouched(db):
    assert _ids(V.server_vulns(db, "z")) == ["GHSA-Z"]
    assert _ids(V.server_vulns(db, "nope")) == []


def test_fault_gate_sees_critical_on_alias(db):
    assert RV.confirmed_fault(db, "gh") is True     # GHSA-B CRITICAL sits on alias gl
    assert RV.confirmed_fault(db, "z") is False


def test_identity_off_falls_back_to_requested_id(db, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert _ids(V.server_vulns(db, "gh")) == ["GHSA-A", "GHSA-S"]
    assert "canonical_server_id" not in V.server_vulns(db, "gl")


def test_missing_identity_table_fails_open(db):
    db.execute(text("DROP TABLE server_identity"))
    db.commit()
    assert _ids(V.server_vulns(db, "gl")) == ["GHSA-B", "GHSA-S"]
    assert RV.confirmed_fault(db, "gl") is True
    assert RV.confirmed_fault(db, "gh") is False


def test_kill_switch_off_still_disabled(db, monkeypatch):
    monkeypatch.setattr(V, "kill_switch_on", lambda: False)
    r = V.server_vulns(db, "gl")
    assert r["status"] == "disabled" and r["vulns"] == []


def test_canonical_gone_from_registry_keeps_requested_links(db):
    db.query(Mo.McpServerRegistry).filter_by(server_id="gh").delete()
    db.commit()
    assert _ids(V.server_vulns(db, "gl")) == ["GHSA-B", "GHSA-S"]   # never fewer than its own links


def test_none_confidence_loses_to_scored_match(db):
    db.add(Mo.VulnLink(advisory_id="GHSA-A", server_id="gl", match_basis="repo_exact",
                       match_value="repo:gl-none", match_confidence=None))
    db.commit()
    a = [v for v in V.server_vulns(db, "gl")["vulns"] if v["id"] == "GHSA-A"]
    assert len(a) == 1 and a[0]["match_confidence"] == 1.0
