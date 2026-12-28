"""A package whose current release is confirmed malicious shows CRITICAL on every surface, only when switched on, and it undoes."""
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rating_evidence as R
import served_tier as ST
import trust_gating_override as T
import version_floors as VF
import version_status as VS
from app import mcp_endpoint as M, public_pages as P
from app.models import Base, McpLlmAxisScore, McpServerRegistry
from tests.test_registry_tier_follows_served import B, row

URL = "https://www.npmjs.com/package/postmark-mcp"
SID = "2148b9452821f5c784989b8f9b38dcbe"
ROOT = Path(__file__).resolve().parents[1]


def _refresh_module():
    sys.path.insert(0, str(ROOT / "tools" / "evidence"))
    spec = importlib.util.spec_from_file_location("version_floor_refresh", ROOT / "tools/evidence/version_floor_refresh.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(VS.ENV_SWITCH, "1")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv(VS.ENV_SWITCH, "0")


def test_checked_in_switch_is_on_and_the_table_is_what_was_verified(monkeypatch):
    # ON since 2026-12-28 (the owner's "Automatic from now on", 2026-12-23): with no env var set,
    # the checked-in switch file decides, as it does for the registry sync and the backfill.
    monkeypatch.delenv(VS.ENV_SWITCH, raising=False)
    assert VF.enabled() is True and VF.floor_for(URL) is not None
    assert set(VF.FLOORS) == {("npm", "postmark-mcp"), ("npm", "proxy-seller-mcp"),
                              ("npm", "@bestcoolman/dev-mcp"), ("npm", "mem0-mcp-server")}
    assert VF.server_ids() == frozenset(i for e in VF.FLOORS.values() for i in e["server_ids"])
    assert len(VF.server_ids()) == 4
    assert all(e["state"] in VF.FINDINGS and e["advisory"].startswith("MAL-") for e in VF.FLOORS.values())


def test_off_changes_nothing(off):
    assert ST.published_tier(URL, "postmark-mcp", {"overall_risk": "HIGH"}) == "HIGH"
    assert T.trust_gate(URL, "postmark-mcp", {"overall_risk": "HIGH"})["report"] is None
    import decided_rating_changes as DRC
    assert T.reported_server_ids() == T.REPORTED_SERVER_IDS | DRC.server_ids()


@pytest.mark.parametrize("label", ST.TIERS)
def test_on_floors_the_exact_package_link_and_only_a_rated_listing(on, label):
    assert ST.published_tier(URL, "postmark-mcp", {"overall_risk": label}) == "CRITICAL"
    assert ST.published_tier(URL, "postmark-mcp", {}) is None
    g = T.trust_gate(URL, "postmark-mcp", {"overall_risk": label, "maintainer_trust": "ESTABLISHED"})
    assert g["published_overall_risk"] == "CRITICAL" and not g["trusted"] and g["report"]["advisory"] == "MAL-2025-47604"
    assert SID in T.reported_server_ids()


@pytest.mark.parametrize("url", [
    "https://www.npmjs.com/package/postmark-mcp-server", "https://www.npmjs.com/package/@acme/postmark-mcp",
    "https://www.npmjs.com/package/postmark-mcp/v/1.0.0", "https://npmjs.com.evil.io/package/postmark-mcp",
    "https://evil.io/www.npmjs.com/package/postmark-mcp", "https://user@www.npmjs.com/package/postmark-mcp",
    "https://pypi.org/project/postmark-mcp", "https://github.com/ActiveCampaign/postmark-mcp",
    "https://github.com/zonnepanelendelen/postmark_mcp", "npm:postmark-mcp", None, "",
])
def test_nothing_else_moves(on, url):
    assert VF.floor_for(url) is None
    assert ST.published_tier(url, "postmark-mcp", {"overall_risk": "MEDIUM"}) == "MEDIUM"


def test_package_links_are_read_strictly():
    assert VF.package_of("https://npmjs.com/package/%40postman%2Fpostman-mcp-server/") == ("npm", "@postman/postman-mcp-server")
    assert VF.package_of("https://pypi.org/project/Some_MCP/") == ("pypi", "some-mcp")
    assert VF.package_of("https://www.npmjs.com:8443/package/x") is None
    assert VF.package_of("ftp://www.npmjs.com/package/x") is None


def test_switching_off_restores_the_models_rating(monkeypatch):
    monkeypatch.setenv(VS.ENV_SWITCH, "0")
    assert B.plan_row(*row(url=URL, overall="HIGH", current="CRITICAL"))[1] == ("s1", "CRITICAL", "HIGH")
    monkeypatch.setenv(VS.ENV_SWITCH, "1")
    assert B.plan_row(*row(url=URL, overall="HIGH", current="HIGH"))[1] == ("s1", "HIGH", "CRITICAL")


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add(McpServerRegistry(server_id=SID, name="postmark-mcp", url=URL, registry_source="npm",
                            description="MCP server for Postmark email", risk_tier="HIGH"))
    for i, (axis, label) in enumerate({"overall_risk": "HIGH", "network_egress": "EXTERNAL"}.items(), 1):
        s.add(McpLlmAxisScore(id=i, server_id=SID, axis_name=axis, label=label, p_top=.8, model_version="v5",
                              scored_at=datetime.now(timezone.utc)))
    s.commit()
    yield s
    s.close()


@pytest.mark.parametrize("unrated", ["0", "1"])
def test_every_surface_shows_critical_with_the_dated_record(db, monkeypatch, on, unrated):
    monkeypatch.setenv(R.ENV_SWITCH, unrated)
    view = P.load_public_view(db, SID)
    page = P.render_page(view)
    assert "CRITICAL · Current release reported as compromised" in page
    assert "OpenSSF malicious-packages record MAL-2025-47604, published 26 September 2025, lists this package" in page
    assert "https://osv.dev/vulnerability/MAL-2025-47604" in page and "Read the OpenSSF malicious-packages record" in page
    assert "stood for two weeks" in page and "was High." in page
    assert "<td>Overall<" not in page and "model certainty 0" not in page and "names this repository" not in page
    # the page's own rule (tests/test_public_pages.py): we never call a listing malicious in our own words
    assert "malicious " not in page.lower().replace("does not mean it is malicious", "")
    p = M.assessment_payload(view)
    assert p["tier"] == "CRITICAL" and p["report"]["advisory"] == "MAL-2025-47604"
    assert p["report"]["url"] in M._assessment_text(p)


def test_page_is_unchanged_while_off(db, off):
    page = P.render_page(P.load_public_view(db, SID))
    assert "HIGH" in page and "MAL-2025-47604" not in page and "reported as compromised" not in page


# ---- the refresh: what starts a floor, what ends it, what leaves it alone ----
def _status(state, malicious=False, published=None, reason=None, release="2.0.0", left=()):
    return {"state": state, "malicious": malicious, "reason": reason, "current_release_published": published,
            "current_release": release,
            "advisories": [{"id": "MAL-9", "kind": VS.MALICIOUS, "published": "2026-01-02", "still_installable": list(left)}]}


CAND = {("npm", "p"): {"advisory": "MAL-9", "server_ids": ("aa",)}}
HELD = {("npm", "p"): {"advisory": "MAL-9", "date": "2026-01-02", "state": "CURRENT_AFFECTED", "since": "2026-01-03",
                       "checked": "2026-01-03", "server_ids": ("aa",)}}
COOLING = {("npm", "p"): dict(HELD[("npm", "p")], clean_release="2.0.0", clean_since="2026-02-10")}


@pytest.mark.parametrize("floors,candidates,status,want_kept,want_result", [
    ({}, CAND, _status(VS.CURRENT_AFFECTED, True), True, "started"),
    ({}, CAND, _status(VS.WITHDRAWN, True), True, "started"),
    ({}, CAND, _status(VS.PAST_ONLY, published="2020-01-01"), False, "not_started"),      # a past version never raises
    ({}, CAND, _status(VS.UNKNOWN, reason="whole_package_claim"), False, "not_started"),
    ({}, CAND, _status(VS.WITHDRAWN, False, reason="removal_not_confirmed"), False, "not_started"),
    ({}, CAND, _status(VS.CURRENT_AFFECTED, False), False, "not_started"),                # a vulnerability
    (HELD, {}, _status(VS.CURRENT_AFFECTED, True), True, "kept"),
    (HELD, {}, _status(VS.UNKNOWN, reason="could_not_evaluate"), True, "held_unread"),    # a failed read ends nothing
    (HELD, {}, _status(VS.PAST_ONLY, published="2020-01-01"), True, "cooling_off"),       # first clean read today
    (COOLING, {}, _status(VS.PAST_ONLY), False, "ended"),                                 # same release, clean 19 days
    (COOLING, {}, _status(VS.PAST_ONLY, release="2.0.1"), True, "cooling_off"),           # a new release restarts it
    (COOLING, {}, _status(VS.PAST_ONLY, left=["1.9.0"]), True, "cooling_off"),            # a bad version still installs
    (COOLING, {}, _status(VS.UNKNOWN, reason="could_not_evaluate"), True, "held_unread"),
    (HELD, {}, _status(VS.NONE_KNOWN), False, "ended"),                                   # record withdrawn
])
def test_refresh_decisions(monkeypatch, floors, candidates, status, want_kept, want_result):
    monkeypatch.delenv(VS.ENV_SWITCH, raising=False)
    refresh = _refresh_module()
    new, lapsed, log = refresh.refresh(floors, candidates, "2026-03-01", status_for=lambda *a: status)
    assert (("npm", "p") in new) is want_kept and log[0]["result"] == want_result
    assert lapsed == (["aa"] if want_result == "ended" else [])
    assert VS.ENV_SWITCH not in __import__("os").environ                 # the tool never leaves the switch on
    if want_result == "held_unread":
        assert new[("npm", "p")] == floors[("npm", "p")]


def test_pointing_latest_at_an_old_release_does_not_end_a_floor(monkeypatch):
    """The clock is ours: it starts the day we first read clean, never on the release's own date."""
    monkeypatch.delenv(VS.ENV_SWITCH, raising=False)
    refresh = _refresh_module()
    old = _status(VS.PAST_ONLY, published="2019-01-01", release="1.0.0")
    floors, day = dict(HELD), 0
    for day, date in enumerate(["2026-03-01", "2026-03-08", "2026-03-14"]):
        floors, lapsed, log = refresh.refresh(floors, {}, date, status_for=lambda *a: old)
        assert ("npm", "p") in floors and log[0]["result"] == "cooling_off" and not lapsed
        assert floors[("npm", "p")]["clean_since"] == "2026-03-01"
    floors, lapsed, log = refresh.refresh(floors, {}, "2026-03-15", status_for=lambda *a: old)
    assert floors == {} and lapsed == ["aa"] and log[0]["result"] == "ended"
    # a bad read in the middle restarts the clock
    floors, _, _ = refresh.refresh(dict(COOLING), {}, "2026-03-01", status_for=lambda *a: _status(VS.CURRENT_AFFECTED, True))
    assert "clean_since" not in floors[("npm", "p")]


def test_every_record_for_a_package_is_read_and_survives_the_rewrite():
    refresh = _refresh_module()
    cands = refresh.parse_candidates("npm:p=MAL-9+MAL-10@aa\n")
    assert cands[("npm", "p")]["also"] == ("MAL-10",)
    asked = []

    def status_for(eco, pkg, ids, today):
        asked.append(ids)
        return _status(VS.CURRENT_AFFECTED, True)
    new, _, _ = refresh.refresh({}, cands, "2026-03-01", status_for=status_for)
    assert asked == [["MAL-9", "MAL-10"]] and new[("npm", "p")]["also"] == ("MAL-10",)
    scope: dict = {}
    exec(refresh.render({("npm", "p"): dict(COOLING[("npm", "p")], also=("MAL-10",))}, []), scope)   # noqa: S102
    assert scope["FLOORS"][("npm", "p")]["also"] == ("MAL-10",)
    assert scope["FLOORS"][("npm", "p")]["clean_since"] == "2026-02-10"


def test_refresh_survives_an_unreadable_package_and_writes_a_loadable_table(monkeypatch):
    refresh = _refresh_module()

    def boom(*a):
        raise OSError("registry down")
    new, lapsed, _ = refresh.refresh(dict(HELD), CAND, "2026-03-01", status_for=boom)
    assert new == HELD and lapsed == []
    block = refresh.render(new, ["bb"])
    scope: dict = {}
    exec(block, scope)                                                   # noqa: S102 -- our own generated literal
    assert scope["FLOORS"] == HELD and scope["LAPSED_SERVER_IDS"] == ("bb",)
    text = (ROOT / "version_floors.py").read_text()
    head, rest = text.split(refresh.BEGIN, 1)
    assert head + refresh.render(dict(VF.FLOORS), list(VF.LAPSED_SERVER_IDS)) + rest.split(refresh.END, 1)[1] == text


def test_candidate_lines():
    refresh = _refresh_module()
    got = refresh.parse_candidates("npm:@a/b=MAL-1@aa,bb  # note\njunk\npypi:x=MAL-2@cc\nnpm:y=MAL-3@NOT-HEX\n")
    assert got == {("npm", "@a/b"): {"advisory": "MAL-1", "server_ids": ("aa", "bb")},
                   ("pypi", "x"): {"advisory": "MAL-2", "server_ids": ("cc",)}}


def test_npm_holding_releases_are_not_releases_of_the_package(monkeypatch):
    """What npm leaves behind when it removes malware (seen on proxy-seller-mcp, 2026-12-23)."""
    _refresh_module()
    import version_status_report as REP
    npm = {"name": "npm", "email": "npm@npmjs.com"}
    doc = {"dist-tags": {"latest": "0.0.1-security"},
           "versions": {"0.0.0-stage": {"description": "Temporary package for staged publishing", "_npmUser": npm},
                        "0.0.1-security": {"description": "security holding package", "_npmUser": npm}},
           "time": {"created": "x", "modified": "y", "0.1.7": "2026-06-10T09:35:32Z", "0.2.3": "2026-08-10T13:32:23Z",
                    "0.0.0-stage": "2026-12-03T14:53:44Z", "0.0.1-security": "2026-12-03T14:57:53Z"}}
    adv = {"id": "MAL-2026-10541", "published": "2026-06-11T00:00:00Z",
           "affected": [{"package": {"name": "proxy-seller-mcp", "ecosystem": "npm"}, "versions": ["0.1.7"]}]}
    from urllib.parse import urlsplit
    monkeypatch.setattr(REP, "_get", lambda url: doc if urlsplit(url).hostname == "registry.npmjs.org" else adv)
    rel = REP.releases("npm", "proxy-seller-mcp")
    assert rel["registry_removed"] and rel["installable"] == [] and rel["latest"] is None
    assert rel["ever_published"] == ["0.1.7", "0.2.3"]
    st = REP.status_for("npm", "proxy-seller-mcp", ["MAL-2026-10541"], "2026-12-23")
    assert st["state"] == VS.WITHDRAWN and st["malicious"] and st["registry_removed"]
    # a publisher's own "-security" release is an ordinary release
    own = {"dist-tags": {"latest": "0.1.2-security"}, "time": {"0.1.2-security": "2026-01-01T00:00:00Z"},
           "versions": {"0.1.2-security": {"description": "a secure server", "_npmUser": {"name": "someone"}}}}
    monkeypatch.setattr(REP, "_get", lambda url: own)
    assert REP.releases("npm", "mcp-secure-server")["installable"] == ["0.1.2-security"]
