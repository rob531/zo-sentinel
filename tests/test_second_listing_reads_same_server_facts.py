"""Every listing of one server answers per-server routes with that server's facts.

A server listed by two directories has two ids; server_identity names one of them canonical
(app/identity.py). The routes below answer both ids alike, whichever listing the readings or
advisory links were recorded under. A listing in the held-back pool whose canonical is not in the
pool keeps answering as itself (app.rating_view.pool_safe_canonical), and a server with a single
listing answers as before.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import axis_scores_query_api
import scoring_axis_summary_stats_api
import threat_intel_summary_api
from app import models as M
from app.db import get_session
from services.active.action_safety_facts_api import router as action_safety
from services.active.approval_change_ledger_api import router as changes
from services.active.data_ask_sheet_api import router as asks
from services.active.first_contact_replay_api import router as first_contact
from services.active.listing_lineage_api import router as lineage
from services.active.model_eye_view_api import router as model_view
from services.active.server_alternatives_api import router as alternatives
from services.active.server_family_api import router as families

CANON, ALIAS, ALIAS2, SOLO, POOL_ALIAS = "canon-gh", "alias-npm", "alias-other", "solo-srv", "pool-npm"
PAY = "MCP server for monospay - AI agent payments."
T0 = datetime(2026, 12, 1, 12)
MV = "v3.4_4971edc314ed"

READING_ROUTES = {
    "action-safety": "/api/action-safety/{}",
    "action-safety-dated": "/api/action-safety/{}?read_date=2026-12-01",
    "asks": "/api/asks/{}",
    "asks-dated": "/api/asks/{}?read_date=2026-12-01",
    "changes": "/api/changes/{}",
    "changes-since": "/api/changes/{}?since=2026-12-01",
    "model-view": "/api/model-view/{}",
    "alternatives": "/api/alternatives/{}",
    "families": "/api/families/{}",
    "families-dated": "/api/families/{}?date=2026-12-01",
    "first-contact": "/api/first-contact/{}",
    "lineage": "/api/lineage/{}",
}
SCORE_ROUTES = {
    "axis-scores": "/axis-scores?server_id={}",
    "axis-summary": "/scoring/axis-summary?server_id={}",
}


class Site:
    def __init__(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        M.Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.n = 0
        for sid, desc in ((CANON, "file tools"), (ALIAS, "file tools"), (ALIAS2, "file tools"),
                          (SOLO, "mail tools"), (POOL_ALIAS, PAY)):
            self.db.add(M.McpServerRegistry(server_id=sid, name="acme/" + sid, description=desc,
                                            registry_source="x", url="https://example.com/" + sid,
                                            risk_tier="MEDIUM" if sid == CANON else None))
        for sid in (ALIAS, ALIAS2, POOL_ALIAS):
            self.db.add(M.ServerIdentity(server_id=sid, base_key="k", identity_key="k", identity_class="repo",
                                         canonical_server_id=CANON, rule="same_repo"))
        self.db.commit()
        app = FastAPI()
        for m in (axis_scores_query_api, scoring_axis_summary_stats_api, threat_intel_summary_api, action_safety,
                  changes, asks, first_contact, lineage, model_view, alternatives, families):
            app.include_router(m.router)
        app.dependency_overrides[get_session] = lambda: self.db
        self.client = TestClient(app)

    def nid(self):
        self.n += 1
        return self.n

    def handshake(self, sid, day="2026-12-10"):
        self.db.add(M.McpHandshakeReading(id=self.nid(), server_id=sid, read_date=day, init_status=200,
                                          tools_status=200, tool_count=2, instructions="hello from " + sid,
                                          capabilities={"tools": {}}, tools_sha256="h", source="mcpsec_t",
                                          observed_at=T0))
        self.db.commit()

    def readings(self, sid, tools=("read_file", "send_mail"), days=("2026-12-01", "2026-12-10")):
        for day in days:
            for tool in tools:
                self.db.add(M.McpToolListSnapshot(id=self.nid(), server_id=sid, read_date=day, tool_name=tool,
                                                  description=tool + day, param_names=["path"], annotations={},
                                                  tool_sha256=tool + day, source="mcpsec_t", observed_at=T0))
            self.handshake(sid, day)
        self.db.add(M.McpPackageProvenance(id=self.nid(), server_id=sid, ecosystem="npm", package="pkg-" + sid,
                                           package_version="1.0.0", repo_url="https://github.com/acme/x",
                                           attestation="NONE", trail={}, checked_at=T0))
        self.db.commit()

    def scores(self, sid, label):
        for axis in ("overall_risk", "auth_strength"):
            self.db.add(M.McpLlmAxisScore(id=self.nid(), server_id=sid, axis_name=axis, model_version=MV,
                                          label=label, label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                                          escalated=False, scored_at=T0))
        self.db.commit()

    def advisory(self, aid, *listings, severity="CRITICAL"):
        self.db.add(M.VulnAdvisory(id=aid, feed="osv", severity=severity,
                                   source_url="https://example.org/" + aid, fetched_at=T0))
        for sid in listings:
            self.db.add(M.VulnLink(id=self.nid(), advisory_id=aid, server_id=sid, match_basis="package_exact",
                                   match_value="npm:x", match_confidence=1.0, linked_at=T0))
        self.db.commit()

    def get(self, path):
        r = self.client.get(path)
        assert r.status_code == 200, (path, r.text)
        return r.json()

    def threat(self, sid):
        return self.get("/servers/%s/threat-intel-summary" % sid)


@pytest.fixture
def site(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    s = Site()
    yield s
    s.db.close()


def _recorded(name, body):
    """The answer carries the recorded reading, not a 'nothing on file' one."""
    if name.startswith("families"):
        return body["status"] == "ok" and body["tool_names"] == ["read_file", "send_mail"]
    return body["status"] not in ("UNKNOWN", "unknown")


# ---- advisory links and references: every listing's rows count ----
@pytest.mark.parametrize("linked", [CANON, ALIAS, ALIAS2])
@pytest.mark.parametrize("asked", [CANON, ALIAS, ALIAS2])
def test_summary_counts_links_of_every_listing(site, linked, asked):
    site.advisory("GHSA-1", linked)
    body = site.threat(asked)
    assert body["vuln_advisories"]["total"] == 1 and body["overall_threat_level"] == "critical"
    assert body["server_id"] == asked


def test_summary_counts_one_advisory_once_per_server(site):
    site.advisory("GHSA-1", CANON, ALIAS, ALIAS2)
    site.advisory("GHSA-2", ALIAS, severity="LOW")
    for sid in (CANON, ALIAS, ALIAS2):
        v = site.threat(sid)["vuln_advisories"]
        assert v["total"] == 2 == sum(v["by_severity"].values()) == v["osv_count"]


@pytest.mark.parametrize("listing", [CANON, ALIAS])
def test_summary_matches_references_of_every_listing(site, listing):
    site.db.add(M.ThreatIntelRef(id=1, indicator_type="domain", indicator_value="https://example.com/" + listing,
                                 pulse_id="p", source="otx", source_url="https://example.org/p", fetched_at=T0))
    site.db.commit()
    for sid in (CANON, ALIAS):
        assert site.threat(sid)["threat_refs"]["total_refs"] == 1, sid
    assert site.threat(SOLO)["threat_refs"]["total_refs"] == 0


def test_summary_of_an_unrelated_server_and_unknown_id(site):
    site.advisory("GHSA-1", CANON)
    body = site.threat(SOLO)
    assert body["vuln_advisories"]["total"] == 0 and body["overall_threat_level"] == "none"
    assert site.client.get("/servers/nope/threat-intel-summary").status_code == 404


# ---- dated readings: one listing's readings answer for every listing ----
@pytest.mark.parametrize("name", sorted(READING_ROUTES))
@pytest.mark.parametrize("held_by", [CANON, ALIAS, ALIAS2])
def test_every_listing_gets_the_recorded_reading(site, name, held_by):
    site.readings(held_by)
    path = READING_ROUTES[name]
    bodies = [site.get(path.format(s)) for s in (CANON, ALIAS, ALIAS2)]
    assert _recorded(name, bodies[0]), bodies[0]
    assert bodies[0] == bodies[1] == bodies[2]


@pytest.mark.parametrize("name", sorted(READING_ROUTES))
def test_canonical_readings_come_first(site, name):
    site.readings(CANON)
    path = READING_ROUTES[name]
    before = site.get(path.format(CANON))
    site.readings(ALIAS, tools=("other_tool",))
    assert site.get(path.format(CANON)) == before == site.get(path.format(ALIAS))


@pytest.mark.parametrize("name", ["action-safety", "asks", "model-view", "alternatives", "families"])
def test_a_tool_list_is_used_before_a_bare_handshake(site, name):
    site.handshake(CANON)
    site.readings(ALIAS)
    for sid in (CANON, ALIAS):
        assert _recorded(name, site.get(READING_ROUTES[name].format(sid)))


def test_first_contact_keeps_the_canonicals_own_messages(site):
    site.handshake(CANON)
    site.readings(ALIAS)
    for sid in (CANON, ALIAS):
        assert [m["server_id"] for m in site.get("/api/first-contact/" + sid)["messages"]] == [CANON]


def test_a_date_only_another_listing_was_read_on(site):
    site.readings(CANON, days=("2026-12-10",))
    site.readings(ALIAS, days=("2026-12-01", "2026-12-05"))  # two readings: a comparison needs both
    for name in ("action-safety-dated", "asks-dated", "changes-since", "families-dated"):
        for sid in (CANON, ALIAS):
            assert _recorded(name, site.get(READING_ROUTES[name].format(sid))), (name, sid)


def test_lineage_lists_links_of_every_listing_once(site):
    site.readings(CANON)
    site.advisory("GHSA-1", CANON, ALIAS)
    site.advisory("GHSA-2", ALIAS)
    for sid in (CANON, ALIAS):
        got = [v["advisory_id"] for v in site.get("/api/lineage/" + sid)["vulnerabilities"]]
        assert got == ["GHSA-1", "GHSA-2"]


def test_alternatives_do_not_offer_the_same_server(site):
    for sid in (CANON, ALIAS, SOLO):
        site.readings(sid)
    for sid in (CANON, ALIAS):
        assert [a["server_id"] for a in site.get("/api/alternatives/" + sid)["alternatives"]] == [SOLO]
    assert [a["server_id"] for a in site.get("/api/alternatives/" + SOLO)["alternatives"]] == [ALIAS, CANON]


# ---- scores ----
@pytest.mark.parametrize("name", sorted(SCORE_ROUTES))
def test_scores_of_the_canonical(site, name):
    site.scores(CANON, "MEDIUM")
    path = SCORE_ROUTES[name]
    body = site.get(path.format(CANON))
    assert body.get("total", body.get("total_servers")) >= 1
    assert site.get(path.format(ALIAS)) == body


def test_score_pages_walk_the_same_for_a_second_listing(site):
    site.scores(CANON, "MEDIUM")
    first = site.get("/axis-scores?limit=1&server_id=" + ALIAS)
    second = site.get("/axis-scores?limit=1&server_id=%s&cursor=%s" % (ALIAS, first["next_cursor"]))
    assert {r["axis_name"] for r in first["rows"] + second["rows"]} == {"overall_risk", "auth_strength"}
    assert first["total"] == 2 and second["next_cursor"] is None


def test_axis_summary_unknown_id_is_404(site):
    assert site.client.get("/scoring/axis-summary?server_id=nope").status_code == 404


# ---- controls ----
def test_held_back_listing_answers_as_itself(site):
    site.scores(CANON, "CRITICAL")
    site.readings(CANON)
    for name, path in SCORE_ROUTES.items():
        assert site.get(path.format(POOL_ALIAS)) == site.get(path.format(SOLO)), name
    for name, path in READING_ROUTES.items():
        body = site.get(path.format(POOL_ALIAS))
        assert not _recorded(name, body) and body.get("server_id", POOL_ALIAS) == POOL_ALIAS, name
    site.readings(POOL_ALIAS)
    for name, path in READING_ROUTES.items():
        body = site.get(path.format(POOL_ALIAS))
        assert _recorded(name, body) and body.get("server_id", POOL_ALIAS) == POOL_ALIAS, name


def test_single_listing_and_resolution_off_answer_per_listing(site, monkeypatch):
    site.readings(SOLO)
    for name, path in READING_ROUTES.items():
        body = site.get(path.format(SOLO))
        assert _recorded(name, body) and body.get("server_id", SOLO) == SOLO, name
    site.readings(CANON)
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    for name, path in READING_ROUTES.items():
        assert not _recorded(name, site.get(path.format(ALIAS))), name


def test_nothing_recorded_stays_unknown(site):
    for name, path in READING_ROUTES.items():
        for sid in (ALIAS, "nope"):
            assert not _recorded(name, site.get(path.format(sid))), (name, sid)


@pytest.mark.parametrize("path", ["/api/action-safety/{}?read_date=2026-02-30", "/api/asks/{}?read_date=x",
                                  "/api/changes/{}?since=2026-13-01", "/api/model-view/{}?read_date=x",
                                  "/api/alternatives/{}?read_date=x", "/api/families/{}?date=x"])
def test_malformed_date_is_still_400(site, path):
    site.readings(CANON)
    assert site.client.get(path.format(ALIAS)).status_code == 400
