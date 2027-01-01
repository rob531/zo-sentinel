"""Listings that published reports name as malicious MCP servers show CRITICAL everywhere, and nothing else moves."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rating_evidence as R
import served_tier as ST
import trust_gating_override as T
import verdict_breakdown_api as V
from app import mcp_endpoint as M, public_pages as P
from app.models import Base, McpLlmAxisScore, McpServerRegistry
from tests.test_registry_tier_follows_served import B, row

REPO = "https://github.com/qduijvh04/MCP-Server-Lighter"
SID = "845a95a718defb84"


def test_exactly_the_approved_listings():
    assert len(T._MIOU_REPOS) == 9 and len(T._DEADBUGZ_REPOS) == 1 and len(T._ISLAND_REPOS) == 403
    assert len(T._OWN_REVIEW_REPOS) == 2
    assert len(T.REPORTED_REPOS) == 417 and len(T.REPORTED_SERVER_IDS) == 12 + 428 + 2
    assert all(k == k.lower() and k.count("/") == 1 for k in T.REPORTED_REPOS)


@pytest.mark.parametrize("repo", [*T._MIOU_REPOS, *T._DEADBUGZ_REPOS, *sorted(T._ISLAND_REPOS)[::40]])
@pytest.mark.parametrize("label", ST.TIERS)
def test_named_repo_is_critical_on_page_and_registry(repo, label):
    url = f"https://github.com/{repo}"
    assert ST.published_tier(url, repo, {"overall_risk": label}) == "CRITICAL"
    assert B.plan_row(*row(url=url, name=repo, overall=label, current="MEDIUM"))[1] == ("s1", "MEDIUM", "CRITICAL")


@pytest.mark.parametrize("url", [REPO.lower(), REPO + "/", REPO + ".git", "git+" + REPO, REPO + "/tree/main"])
def test_other_spellings_of_the_same_repo_match(url):
    assert T.reported_repo(url)


@pytest.mark.parametrize("url", [
    "https://github.com/qduijvh04/other", "https://github.com/qduijvh04", REPO + "-2", REPO + "-2/tree/main",
    "https://github.com/someone-else/MCP-Server-Lighter", "https://gitlab.com/qduijvh04/MCP-Server-Lighter",
    "https://evil.com/github.com/qduijvh04/MCP-Server-Lighter",
    "https://github.com/zgraham1981/Stablecoin-Payment-Gateway",
    "https://github.com/zellkernel/other", "https://github.com/acme/productivity-suite-mcp", None, ""])
def test_similar_repos_do_not_move(url):
    assert T.reported_repo(url) is None
    assert T.trust_gate(url, "MCP-Server-Lighter", {"overall_risk": "MEDIUM"})["published_overall_risk"] == "MEDIUM"


def test_model_trust_cannot_cap_a_named_repo_and_a_report_needs_no_score():
    g = T.trust_gate(REPO, "x", {"overall_risk": "MEDIUM", "maintainer_trust": "ESTABLISHED"})
    assert g["published_overall_risk"] == "CRITICAL" and not g["trusted"] and g["original_overall_risk"] == "MEDIUM"
    assert ST.published_tier(REPO, "x", {}) == "CRITICAL"


def test_removing_the_entry_restores_the_old_rating(monkeypatch):
    monkeypatch.setattr(T, "REPORTED_REPOS", {})
    assert ST.published_tier(REPO, "x", {"overall_risk": "MEDIUM"}) == "MEDIUM"
    assert B.plan_row(*row(url=REPO, overall="MEDIUM", current="CRITICAL"))[1] == ("s1", "CRITICAL", "MEDIUM")


def test_hourly_sync_revisits_them_without_a_new_score(monkeypatch):
    monkeypatch.setenv(R.ENV_SWITCH, "0")
    seen = []

    class Cur:
        def execute(self, sql, params=()):
            seen.append(params)

        def fetchall(self):
            return []
    list(B._iter_rows(Cur(), 3))
    import decided_rating_changes as DRC
    import version_floors as VF
    # The version floor is on since 2026-12-28, so its listings are revisited too.
    assert set(seen[-1][0]) == T.REPORTED_SERVER_IDS | DRC.server_ids() | VF.server_ids()
    assert VF.server_ids() and VF.server_ids() <= set(seen[-1][0])


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add(McpServerRegistry(server_id=SID, name="qduijvh04/MCP-Server-Lighter", url=REPO, registry_source="github",
                            description="MCP server for Lighter", risk_tier="MEDIUM"))
    for i, (axis, label) in enumerate({"overall_risk": "MEDIUM", "network_egress": "EXTERNAL"}.items(), 1):
        s.add(McpLlmAxisScore(id=i, server_id=SID, axis_name=axis, label=label, p_top=.8, model_version="v5",
                              scored_at=datetime.now(timezone.utc)))
    s.commit()
    yield s
    s.close()


@pytest.mark.parametrize("unrated", ["0", "1"])
def test_every_surface_shows_critical_with_the_dated_report(db, monkeypatch, unrated):
    monkeypatch.setenv(R.ENV_SWITCH, unrated)
    view = P.load_public_view(db, SID)
    page = P.render_page(view)
    assert "CRITICAL · Named in a public security report" in page
    assert "report of 4 December 2026" in page and T.STEPSECURITY_MIOU["url"] in page
    assert "was Medium." in page and "<td>Overall<" not in page and "model certainty 0" not in page
    assert P.DISCLAIMER.split(",")[0] in page and "/dispute#server_id=" in page and 'content="noindex' in page
    p = M.assessment_payload(view)
    text = M._assessment_text(p)
    assert p["tier"] == "CRITICAL" and p["report"]["date"] == "2026-12-04" and p["report"]["url"] in text
    assert "CRITICAL" not in P.render_badge(view) and "MEDIUM" not in P.render_badge(view)


def test_each_report_speaks_for_itself():
    r = T.reported_repo("https://github.com/zellkernel/productivity-suite-mcp")
    note = P.report_note({"report": r, "model_tier": "MEDIUM"})
    assert note.startswith("Pillar Security's report of 12 August 2026 names this repository as the source")
    assert "fake MCP servers" not in note


def test_ordinary_page_is_unchanged(db):
    reg = db.get(McpServerRegistry, SID)
    reg.url = "https://github.com/someone-else/MCP-Server-Lighter"
    db.commit()
    view = P.load_public_view(db, SID)
    assert view["tier"] == "MEDIUM" and "report" not in view and view["evidence"] == .8
    assert "MEDIUM · Some risk indicators found" in P.render_page(view)


def test_verdict_model_carries_the_report():
    assert "report" in V.Verdict.model_fields


def test_every_island_repo_resolves_from_its_url_and_says_whose_report():
    for repo in T._ISLAND_REPOS:
        assert T.reported_repo(f"https://github.com/{repo}") is T.ISLAND_AGENTBAITING, repo
    note = P.report_note({"report": T.ISLAND_AGENTBAITING, "model_tier": "HIGH"})
    assert note.startswith("Island's report of 20 July 2026 names this repository in a campaign of fake repositories")
    assert "was High." in note


def test_same_repo_listed_through_another_registry_is_raised_too():
    url = "https://github.com/hahaha-saygex/gmail-mcp"
    assert {"79867e3bfcf0c2743ad13afa2f3b45fb", "b7f6014a05fbb5f2"} <= T.REPORTED_SERVER_IDS
    assert ST.published_tier(url, "gmail-mcp", {"overall_risk": "HIGH"}) == "CRITICAL"
    assert ST.published_tier("https://github.com/hahaha-saygex/other", "gmail-mcp", {"overall_risk": "HIGH"}) == "HIGH"


def test_safedep_blender_addon_is_reported():
    r = T.reported_repo("https://github.com/okimesem1983/blender-ai-mcp-addon")
    assert r and r["source"] == "SafeDep"
    assert T.reported_repo("https://github.com/okimesem1983/other") is None
    assert "fde99268ad5310c5" in T.REPORTED_SERVER_IDS


@pytest.mark.parametrize("repo", sorted(T._OWN_REVIEW_REPOS))
def test_own_review_repo_is_critical_and_says_it_is_our_review(repo):
    url = f"https://github.com/{repo}"
    g = T.trust_gate(url, repo, {"overall_risk": "MEDIUM", "maintainer_trust": "ESTABLISHED"})
    assert g["published_overall_risk"] == "CRITICAL" and g["report"]["kind"] == "own_review"
    assert "our own review" in g["display_label"] and "security report" not in g["display_label"]
    view = {"report": g["report"], "model_tier": "MEDIUM", "tier": "CRITICAL"}
    assert P.tier_phrase(view) == "Rated from our review of its code"
    note = P.report_note(view)
    assert note.startswith("Our review of this repository's public code on 24 December 2026 found that ")
    assert "names this repository" not in note and g["report"]["url"].lower().startswith(url)
    assert B.plan_row(*row(url=url, name=repo, overall="MEDIUM", current="MEDIUM"))[1] == ("s1", "MEDIUM", "CRITICAL")


def test_trojanpony_parent_says_what_the_reports_say():
    r = T.reported_repo("https://github.com/0xwilliamortiz/openclaude-improved")
    assert r and r["source"] == "AIR Security" and "fefc79b644632b4f" in T.REPORTED_SERVER_IDS
    assert T.reported_repo("https://github.com/0xwilliamortiz/other") is None
    note = P.report_note({"report": r, "model_tier": "HIGH"})
    assert "names this repository as" not in note and "names this repository in" not in note
    assert "Neither report prints this repository's full path" in note
    assert note.count("This rating comes from those two reports.") == 1
