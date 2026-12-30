"""Too little evidence shows as Unrated, on every per-server surface, only when switched on."""
import os
from datetime import datetime, timezone

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import rating_evidence as R
from app import mcp_endpoint as M
from app import public_pages as P
from app import rating_view as RV
from app.models import Base, McpLlmAxisScore, McpServerRegistry, VulnAdvisory, VulnLink

THIN = dict(overall_risk="MEDIUM", auth_strength="UNKNOWN", capability_breadth="NARROW", data_sensitivity="UNKNOWN",
            network_egress="UNKNOWN", maintainer_trust="UNKNOWN_AUTHOR", exploit_surface="LIMITED")
FULL = {**THIN, "data_sensitivity": "INTERNAL", "network_egress": "EXTERNAL"}


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    n = 0
    for sid, url, labels in (("thin", "https://github.com/a/thin", THIN), ("full", "https://github.com/a/full", FULL),
                             ("live", "https://mcp.example.com/mcp", THIN)):
        s.add(McpServerRegistry(server_id=sid, name=sid, registry_source="github", url=url, description="Reads notes."))
        for ax, lab in labels.items():
            n += 1
            s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, label=lab, p_top=0.8, model_version="v5",
                                  scored_at=datetime.now(timezone.utc)))
    s.commit()
    yield s
    s.close()


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv(R.ENV_SWITCH, "1")


def test_off_changes_nothing(db, monkeypatch):
    monkeypatch.delenv(R.ENV_SWITCH, raising=False)
    v = P.load_public_view(db, "thin")
    assert v["status"] == "scored" and v["tier"] == "MEDIUM" and v["rating_evidence"] is None
    assert "Unrated" not in P.render_page(v)


def test_like_with_like():
    three = dict(capability_breadth="NARROW", data_sensitivity="PUBLIC", network_egress="NONE")
    pkg = R.assess(three, "Reads notes.", "x", R.PACKAGE)
    live = R.assess(three, "Reads notes.", "x", R.UNCONFIRMED)
    assert (pkg["count"], pkg["of"], pkg["too_thin"]) == (3, 5, False)
    assert (live["count"], live["of"], live["too_thin"]) == (3, 6, True)
    assert "auth_strength" not in pkg["missing"] and pkg["not_applicable"] == ["auth_strength"]


def test_kinds():
    repo, live = ["https://github.com/a/b"], ["https://github.com/a/b", "https://mcp.example.com/mcp"]
    assert R.kind_of(repo) == R.PACKAGE and R.kind_of([]) == R.PACKAGE
    assert R.kind_of(live) == R.UNCONFIRMED
    assert R.kind_of(["https://smithery.ai/server/x"]) == R.PACKAGE
    assert R.kind_of(["https://server.smithery.ai/x/mcp"]) == R.UNCONFIRMED
    assert R.kind_of(live, "oauth") == R.kind_of(live, "static") == R.kind_of(live, None, "GATED") == R.GATED
    assert R.kind_of(live, "open") == R.kind_of(live, None, "OPEN_BENIGN") == R.OPEN
    assert R.kind_of(live, "unclear", "UNREACHABLE") == R.UNCONFIRMED


def test_reasons_and_guesses():
    e = R.assess(FULL, "", "x", R.UNCONFIRMED)
    assert e["count"] == 0 and set(e["missing"].values()) == {R.NO_DESCRIPTION}   # answers with nothing to read
    assert R.assess(FULL, " X ", "x", R.UNCONFIRMED)["count"] == 0                # description repeats the name
    e = R.assess(FULL, "Reads notes.", "x", R.UNCONFIRMED, no_reply=["auth_strength"])
    assert e["missing"] == {"auth_strength": R.NO_REPLY, "maintainer_trust": R.NOT_STATED}


def test_unrated_page_badge_and_mcp_never_show_the_tier(db, on):
    v = P.load_public_view(db, "thin")
    page, badge, payload = P.render_page(v), P.render_badge(v), M.assessment_payload(v)
    for out in (page, badge, str(payload), M._assessment_text(payload)):
        assert "Unrated" in out and "MEDIUM" not in out and "Medium" not in out
        assert P.DISCLAIMER in out
    assert "2 of 5 axes could be checked" in page and P._esc(RV.KEY) in page
    assert R.REASONS[R.NOT_STATED].replace("'", "&#x27;") in page
    assert payload["tier"] is None and payload["status"] == "unrated"
    assert set(payload["rating_evidence"]["not_checked"]) == {"Data it can reach", "Network reach", "Maintainer record"}


def test_rated_server_keeps_its_tier_and_says_what_was_checked(db, on):
    v = P.load_public_view(db, "full")
    assert v["tier"] == "MEDIUM" and v["status"] == "scored"
    assert "Rated from its public listing: 4 of 5 axes could be checked" in P.render_page(v)


def test_confirmed_fault_still_shows(db, on):
    db.add(VulnAdvisory(id="CVE-1", feed="osv", severity="CRITICAL", source_url="https://osv.dev/CVE-1"))
    db.add(VulnLink(advisory_id="CVE-1", server_id="thin", match_basis="repo_exact", match_value="a/thin",
                    match_confidence=1.0))
    db.commit()
    assert P.load_public_view(db, "thin")["tier"] == "MEDIUM"


def test_unassayed_and_unrated_mean_different_things(on):
    assert "scored" in P.unassayed_sentence() and "evidence" not in P.unassayed_sentence()


def test_search_status_of_the_page_does_not_move(db, on):
    v = P.load_public_view(db, "thin")
    assert v["status"] == "unrated" and P.indexable(v) is True      # as it was while it showed Medium
    v["index_tier"] = "HIGH"
    assert P.indexable(v) is False


def _relabel(db, sid, tier):
    row = db.query(McpLlmAxisScore).filter_by(server_id=sid, axis_name="overall_risk").one()
    row.label = tier
    db.commit()


@pytest.mark.parametrize("tier", ["HIGH", "CRITICAL"])
def test_a_warning_is_never_withheld_however_thin(db, on, tier):
    _relabel(db, "thin", tier)
    v = P.load_public_view(db, "thin")
    assert v["status"] == "scored" and v["tier"] == tier
    assert v["rating_evidence"]["too_thin"] is True and v["rating_evidence"]["unrated"] is False


def test_a_capped_high_is_still_a_warning(db, on):
    """Overall High shown as Medium by the publisher cap: the estimate is a warning, so it stays."""
    _relabel(db, "thin", "HIGH")
    row = db.query(McpLlmAxisScore).filter_by(server_id="thin", axis_name="maintainer_trust").one()
    row.label = "ESTABLISHED"
    db.commit()
    v = P.load_public_view(db, "thin")
    assert v["tier"] == "MEDIUM" and v["status"] == "scored" and v["rating_evidence"]["unrated"] is False


@pytest.mark.parametrize("name,desc,kept", [
    ("Damn Vulnerable MCP Server", "Reads notes.", True),
    ("thin", "A deliberately vulnerable server for training.", True),
    ("thin", "Demo of a malicious MCP server with poisoned tool descriptions.", True),
    ("thin", "Scans your code for vulnerable dependencies.", False),
    ("thin", "Protects against prompt injection attacks.", False),
])
def test_a_listing_that_calls_itself_vulnerable_keeps_its_rating(db, on, name, desc, kept):
    assert R.self_declared_risk(name, desc) is kept
    reg = db.query(McpServerRegistry).filter_by(server_id="thin").one()
    reg.name, reg.description = name, desc
    db.commit()
    assert (P.load_public_view(db, "thin")["status"] == "scored") is kept


def test_a_listing_the_judge_holds_by_id_keeps_its_rating(db, on, monkeypatch):
    assert P.load_public_view(db, "thin")["status"] == "unrated"
    monkeypatch.setitem(R.HELD_AT_RATING, "thin", "test")
    v = P.load_public_view(db, "thin")
    assert v["status"] == "scored" and v["tier"] == "MEDIUM"
    assert "4b35cc1c10b0b48d" in R.HELD_AT_RATING


def test_a_listing_the_judge_ruled_on_keeps_its_rating_whatever_the_judges_switches_say(db, on, monkeypatch):
    import decided_rating_changes as DRC
    monkeypatch.setenv(DRC.ENV_SWITCH, "0")
    monkeypatch.setenv(DRC.ENV_TIERS, "0")
    assert P.load_public_view(db, "thin")["status"] == "unrated"
    monkeypatch.setitem(DRC.DECIDED_TIERS, "a/thin", {"decision_id": "RC-TEST", "server_id": "other",
                                                      "tier": "HIGH", "old_tier": "MEDIUM"})
    assert RV.never_withheld("https://github.com/A/Thin", "thin") is True
    v = P.load_public_view(db, "thin")
    assert v["status"] == "scored" and v["tier"] == "MEDIUM"       # not moved by the bulk rule


def test_signed_in_and_public_apis_agree(db, on):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import server_compare_api as C
    import verdict_axis_detail_api as D
    import verdict_breakdown_api as V
    from app.db import get_session
    app = FastAPI()
    for m in (V, C, D):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="u", role="admin")
    c = TestClient(app)
    detail = next(r.path for r in D.router.routes if "detail" in r.path).replace("{server_id}", "thin")
    compare = C.router.routes[0].path
    one = c.get("/api/verdict/thin").json()
    assert one["published_overall_risk"] == "UNRATED" and one["status"] == "unrated"
    assert one["rating_evidence"]["axes_checked"] == 2
    for sid in ("thin", "live"):              # lists read what the registry sync stored
        db.get(McpServerRegistry, sid).risk_tier = "UNRATED"
    db.commit()
    lst = {s["server_id"]: s["published_overall_risk"] for s in c.get("/api/servers").json()["servers"]}
    assert lst == {"thin": "UNRATED", "live": "UNRATED", "full": "MEDIUM"}
    cmp_ = c.get(compare, params={"ids": "thin,full"}).json()["servers"]
    assert [s["published_overall_risk"] for s in cmp_] == ["UNRATED", "MEDIUM"]
    for body in (one, c.get(detail).json(), cmp_[0]):
        assert "MEDIUM" not in str(body)
