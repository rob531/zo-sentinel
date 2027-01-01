"""One server gives one answer: a public report, a version floor or a decided rating that stands on
any listing of a server is what every listing of that server shows, on the page, the badge, the
tool, the per-server routes and in the registry sync."""
import csv
import importlib.util
import io
import os
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import axis_scores_query_api
import decided_rating_changes as D
import entity_detail_view
import scoring_consistency_audit_api
import server_axis_scores_summary_router
import server_compare_api
import server_registry_search_api
import server_risk_axes_api
import server_verdict_router
import served_tier as ST
import trust_gating_override as T
import verdict_axis_detail_api
import verdict_breakdown_api as V
import verdict_export_router
import verdict_summary_api
import version_floors as F
from app import mcp_endpoint as M
from app import public_pages as P
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity
from app.security import get_principal as get_app_principal

def _registry_sync():
    """tools/rescore/apply_risk_tier_backfill.py, by path: tools/ holds an older module of that name."""
    spec = importlib.util.spec_from_file_location(
        "rescore_tier_backfill", os.path.join(_ROOT, "tools", "rescore", "apply_risk_tier_backfill.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GH, NPM = "https://github.com/", "https://www.npmjs.com/package/"
PKG = next(k[1] for k in F.FLOORS if k[0] == "npm" and not k[1].startswith("@"))
DECIDED = "automatesh/qlik-cloud-mcp"
RAISED = next(k for k, e in D.DECIDED_TIERS.items() if e["old_tier"] == "MEDIUM" and e["tier"] == "HIGH")
REPORTED = next(k for k in T.REPORTED_REPOS if k in T._ISLAND_REPOS)
POOL_TEXT = "An agentic commerce helper for project notes and exports."
AXES = {"auth_strength": "WEAK", "capability_breadth": "BROAD", "data_sensitivity": "INTERNAL",
        "network_egress": "EXTERNAL", "maintainer_trust": "UNKNOWN_AUTHOR", "exploit_surface": "MODERATE"}
SCORE_ROUTES = ("/servers/{}/risk_axes", "/axis-scores/summary/{}", "/servers/{}/axis-scores-summary", "/export/{}")
SYNCED = ("/verdict_summary/{}", "/entity/{}", "/servers/{}/verdict")


class World:
    def __init__(self, db, client):
        self.db, self.client, self.n = db, client, 0

    def listing(self, sid, url, tier="MEDIUM", main=None, desc="Keeps project notes.", source="github", **axes):
        self.db.add(McpServerRegistry(server_id=sid, name=sid, url=url, registry_source=source,
                                      description=desc, risk_tier=tier or "unassessed", scan_count=1))
        if tier:
            for axis, label in {**AXES, "overall_risk": tier, **axes}.items():
                self.n += 1
                self.db.add(McpLlmAxisScore(id=self.n, server_id=sid, axis_name=axis, label=label, p_top=.8,
                                            label_index=1, model_version="v5", scored_at=datetime(2026, 12, 20)))
        if main:
            self.db.add(ServerIdentity(server_id=sid, base_key="k" + main, identity_key="k" + main,
                                       identity_class="merged", canonical_server_id=main, rule="t"))
        self.db.commit()

    def tool(self, sid, **args):
        r = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "get_assessment", "arguments": {"server_id": sid, **args}}})
        return r.json()["result"]["structuredContent"]

    def get(self, path):
        r = self.client.get(path)
        assert r.status_code == 200, (path, r.status_code, r.text[:200])
        return r

    def sync(self):
        """What the registry sync would store for every listing."""
        B = _registry_sync()
        out = {}
        for r in self.db.query(McpServerRegistry).all():
            lab = {a: b for a, b in self.db.query(McpLlmAxisScore.axis_name, McpLlmAxisScore.label)
                   .filter_by(server_id=r.server_id)}
            row = (r.server_id, r.name, r.description, r.url, r.risk_tier, "v5" if lab else None,
                   lab.get("overall_risk"), lab.get("maintainer_trust"))
            from app import rating_view as RV
            others = RV.other_records(self.db, [r.server_id]).get(r.server_id, ())
            target, _ = B.plan_row(*row, others=others)
            out[r.server_id] = target
            if target is not None:
                r.risk_tier = target
        self.db.commit()
        return out

    def score_rows(self, sid):
        """{score route: ({axis: row}, model_overall_risk)}"""
        out = {}
        for path in SCORE_ROUTES:
            r = self.get(path.format(sid))
            if path.startswith("/export"):
                rows = {x["axis_name"]: {k: v or None for k, v in x.items()} for x in csv.DictReader(io.StringIO(r.text))}
                out[path] = rows, (rows.get("overall_risk") or {}).pop("model_overall_risk", None)
            else:
                j = r.json()
                rows = j["axes"] if "axes" in j else j["rows"]
                out[path] = (rows if isinstance(rows, dict) else {x["axis_name"]: x for x in rows}), j["model_overall_risk"]
        return out

    def live(self, sid):
        """The tier each surface that derives its own answer gives for this id."""
        axes = self.get(f"/verdict/{sid}/detail").json()
        return {"tool": self.tool(sid)["tier"], "verdict": self.get(f"/api/verdict/{sid}").json()["published_overall_risk"],
                "compare": self.get(f"/api/compare?ids={sid},{sid}").json()["servers"][0]["published_overall_risk"],
                "detail": axes["derived"]["published_overall_risk"], "detail.verdict": axes["verdict"],
                "detail.risk_tier": axes["risk_tier"],
                "detail.axis": (axes["axes"].get("overall_risk") or {}).get("label"),
                **{p: (rows.get("overall_risk") or {}).get("label") for p, (rows, _) in self.score_rows(sid).items()},
                "list": next(s["published_overall_risk"] for s in self.get(f"/api/servers?q={sid}").json()["servers"]
                             if s["server_id"] == sid)}

    def stored(self, sid):
        return {p: self.get(p.format(sid)).json()["risk_tier"] for p in SYNCED}


@pytest.fixture()
def w(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_MODEL_VERSION_ORDER", "IDENTITY_RESOLVE"):
        monkeypatch.delenv(k, raising=False)
    for k in ("VERSION_AWARE_RATING", "RATING_CHANGE_GATE", "RATING_CHANGE_GATE_TIERS", "UNRATED_DISPLAY",
              "LABEL_BASIS", "VERSION_RATINGS", "COMPROMISED_VERSIONS_NOTE"):
        monkeypatch.setenv(k, "1")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng)
    monkeypatch.setattr(P, "_session", make)
    monkeypatch.setattr(P, "_limited", lambda r: None)
    app = FastAPI()
    for m in (P, M, V, server_verdict_router, verdict_summary_api, verdict_axis_detail_api, entity_detail_view,
              scoring_consistency_audit_api, server_registry_search_api, server_compare_api,
              axis_scores_query_api, server_axis_scores_summary_router, server_risk_axes_api, verdict_export_router):
        app.include_router(m.router)
    db = make()
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="u", role="admin")
    app.dependency_overrides[get_app_principal] = lambda: V.Principal(user_id="u", role="admin")
    yield World(db, TestClient(app))
    db.close()


def everywhere(w, sids, tier):
    everywhere_but_badge(w, sids, tier)
    for sid in sids:
        assert "view assessment" in w.get(f"/badge/{sid}.svg").text        # never a badge with a lower tier


def everywhere_but_badge(w, sids, tier):
    for sid in sids:
        assert set(w.live(sid).values()) == {tier}, (sid, w.live(sid))
    assert {k: v for k, v in w.sync().items() if k in sids} == dict.fromkeys(sids, tier)
    for sid in sids:
        assert set(w.stored(sid).values()) == {tier}, (sid, w.stored(sid))
        page = w.get(f"/s/{sid}").text
        assert f"{tier} ·" in page


def test_version_floor_holds_when_the_main_listing_is_the_repository(w):
    w.listing("repo1", GH + "madeup-owner/" + PKG)
    w.listing("pkg1", NPM + PKG, main="repo1", source="npm")
    assert w.tool("pkg1")["report"]["kind"] == "version_floor"
    everywhere(w, ("repo1", "pkg1"), "CRITICAL")


@pytest.mark.parametrize("repo,tier", [(DECIDED, "CRITICAL"), (RAISED, "HIGH")])
def test_a_decided_rating_shows_on_every_listing(w, repo, tier):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier="LOW")
    w.listing("gh1", GH + repo, main="np1")
    w.listing("gl1", "https://glama.ai/mcp/servers/made-up", main="np1", source="glama", tier="LOW")
    assert w.tool("gh1")["report"]["decision_id"]
    everywhere(w, ("np1", "gh1", "gl1"), tier)


def test_a_public_report_shows_on_every_listing_and_names_the_listing_it_is_about(w):
    w.listing("np1", NPM + "made-up-notes", source="npm")
    w.listing("gh1", GH + REPORTED, main="np1")
    everywhere(w, ("np1", "gh1"), "CRITICAL")
    assert w.tool("np1")["report"]["listing_url"] == GH + REPORTED
    assert GH + REPORTED in w.get("/s/np1").text and "listing_url" not in T.reported(GH + REPORTED)


def test_a_server_whose_main_listing_has_no_score_still_shows_the_record(w):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier=None)
    w.listing("gh1", GH + REPORTED, main="np1")
    assert w.tool("np1")["tier"] == "CRITICAL" and "CRITICAL ·" in w.get("/s/np1").text
    assert w.sync()["np1"] == "CRITICAL"
    assert w.get("/evidence/np1").json()["tier"] == "CRITICAL"


def test_the_most_severe_record_wins(w):
    w.listing("a1", GH + RAISED)
    w.listing("b1", NPM + PKG, main="a1", source="npm")
    everywhere(w, ("a1", "b1"), "CRITICAL")


def test_a_decision_about_another_listing_never_lowers_this_one(w):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier="CRITICAL")
    w.listing("gh1", GH + RAISED, main="np1")
    assert w.tool("gh1")["tier"] == "CRITICAL" and "report" not in w.tool("gh1")


def test_ordinary_groups_and_unlinked_listings_are_unchanged(w):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier="LOW")
    w.listing("gh1", GH + "madeup-owner/notes", main="np1", tier="HIGH")
    w.listing("solo", GH + REPORTED)                                   # same repository, another server
    everywhere(w, ("solo",), "CRITICAL")
    assert w.tool("gh1")["tier"] == "LOW" and "report" not in w.tool("gh1")
    assert w.sync()["np1"] == "LOW"


def test_switched_off_decisions_and_floors_stay_off_on_other_listings(w, monkeypatch):
    for k in ("VERSION_AWARE_RATING", "RATING_CHANGE_GATE"):
        monkeypatch.setenv(k, "0")
    w.listing("np1", NPM + PKG, source="npm")
    w.listing("gh1", GH + DECIDED, main="np1")
    w.listing("repo1", GH + "madeup-owner/x", main="np1")
    assert w.tool("gh1")["tier"] == "MEDIUM"


# ---- links into a reported repository
@pytest.mark.parametrize("tail", ["", "/", ".git", "/tree/main/server", "/blob/main/a/b.py", "/tree/main", "#readme"])
def test_a_report_on_a_repository_covers_links_into_it(w, tail):
    w.listing("sub1", GH + REPORTED + tail)
    everywhere(w, ("sub1",), "CRITICAL")


def test_a_report_that_names_a_sub_folder_does_not_cover_a_different_one(monkeypatch):
    monkeypatch.setitem(T.REPORTED_REPOS, "madeup-owner/mono", {**T.ISLAND_AGENTBAITING, "folder": "packages/a"})
    root = GH + "madeup-owner/mono"
    for covered in ("", "/tree/main", "/tree/main/packages/a", "/tree/main/packages/a/src", "/blob/v1/x/packages/a/i.js"):
        assert T.reported(root + covered), covered
    for other in ("/tree/main/packages/b", "/tree/main/packages/ab"):
        assert T.reported(root + other) is None, other


def test_other_repositories_and_decisions_keep_their_exact_match(w):
    owner, repo = REPORTED.split("/")
    for url in (f"{GH}{owner}", f"{GH}{owner}/{repo}-x/tree/main/a", f"{GH}other/{repo}/tree/main/a",
                f"https://example.com/{REPORTED}/tree/main/a", GH + DECIDED + "/tree/main/server"):
        assert T.reported(url) is None, url
    assert T.reported(GH + DECIDED)


# ---- the agent-payments hold
def _no_model_label(body: str):
    for word in (*AXES.values(), "Medium", "MEDIUM", "old_tier", "model estimate", "Our model"):
        assert word not in body, word


@pytest.mark.parametrize("url,tier", [(GH + REPORTED, "CRITICAL"), (NPM + PKG, "CRITICAL"), (GH + RAISED, "HIGH")])
def test_a_record_shows_through_the_hold_and_the_model_labels_stay_hidden(w, url, tier):
    w.listing("hid1", url, desc=POOL_TEXT)
    a = w.tool("hid1")
    assert (a["status"], a["tier"], a["axes"]) == ("assessed", tier, {}) and a["report"]
    page = w.get("/s/hid1").text
    assert f"{tier} ·" in page and "Under recalibration" not in page
    everywhere(w, ("hid1",), tier)
    for body in (page, str(a), w.get("/evidence/hid1").text, w.get("/verdict/hid1/detail").text,
                 w.get("/api/verdict/hid1").text, w.get("/api/compare?ids=hid1,hid1").text,
                 w.get("/verdict_summary/hid1").text, w.get("/entity/hid1").text,
                 w.get("/servers/hid1/scoring-consistency").text,
                 *(w.get(p.format("hid1")).text for p in SCORE_ROUTES)):
        _no_model_label(body)
    assert w.get("/servers/search?q=hid1").json()["results"][0]["risk_tier"] == tier


def _bare(w, sid, tier):
    """Every score route answers one row: the record's tier, with no figure, date or version of ours."""
    for path, (rows, model) in w.score_rows(sid).items():
        row = rows["overall_risk"]
        assert set(rows) == {"overall_risk"} and row["label"] == tier and model is None, path
        assert {v for k, v in row.items() if k not in ("axis_name", "label")} <= {None}, (path, row)
    d = w.get(f"/verdict/{sid}/detail").json()
    assert set(d["axes"]) == {"overall_risk"} and d["scored_at"] is None
    assert d["derived"]["model_overall_risk"] is d["derived"]["critical_axes"] is None


@pytest.mark.parametrize("sid,desc,tier", [("held", POOL_TEXT, "MEDIUM"), ("new", "Keeps project notes.", None)])
def test_score_routes_give_only_the_records_tier_without_a_shown_label(w, sid, desc, tier):
    w.listing(sid, GH + REPORTED + "/tree/main/server", tier=tier, desc=desc)
    _bare(w, sid, "CRITICAL")


def test_a_held_back_listing_of_a_server_with_a_record_gives_only_its_tier(w):
    w.listing("main1", GH + RAISED)
    w.listing("hid3", NPM + "made-up-notes", main="main1", desc=POOL_TEXT, source="npm")
    _bare(w, "hid3", "HIGH")


def test_score_routes_keep_the_checked_axes_beside_a_record_on_another_listing(w):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier="LOW")
    w.listing("gh1", GH + REPORTED, main="np1", tier="HIGH")
    for path, (rows, model) in w.score_rows("np1").items():
        assert len(rows) == 7 and model == "LOW" and rows["overall_risk"]["p_top"] is None, path
        assert rows["auth_strength"]["label"] == "WEAK", path


def test_a_listing_scored_without_an_overall_label_shows_the_report(w):
    w.listing("part1", GH + REPORTED)
    w.db.query(McpLlmAxisScore).filter_by(server_id="part1", axis_name="overall_risk").delete()
    w.db.commit()
    everywhere(w, ("part1",), "CRITICAL")
    assert all(len(rows) == 7 and model is None for rows, model in w.score_rows("part1").values())


def test_an_unscored_listing_without_a_report_has_no_tier_on_the_score_routes(w):
    for i, url in enumerate((NPM + PKG, GH + DECIDED, GH + "madeup-owner/notes")):
        w.listing(f"n{i}", url, tier=None)
        for path in SCORE_ROUTES[:3]:
            body = w.get(path.format(f"n{i}"))
            assert body.json()["model_overall_risk"] is None and '"overall_risk"' not in body.text, path
        assert w.client.get(f"/export/n{i}").status_code == w.client.get(f"/verdict/n{i}/detail").status_code == 404


def test_a_record_never_lets_a_stored_label_out_before_the_sync(w):
    w.listing("hid1", GH + REPORTED, desc=POOL_TEXT)          # the registry still holds MEDIUM
    assert set(w.stored("hid1").values()) == {"CRITICAL"}


def test_the_hold_still_hides_a_listing_without_a_record(w):
    w.listing("hid2", GH + "madeup-owner/shop", desc=POOL_TEXT, tier="HIGH")
    a = w.tool("hid2")
    assert (a["status"], a["tier"]) == ("under_recalibration", None)
    assert "Under recalibration" in w.get("/s/hid2").text
    assert w.sync()["hid2"] is None and set(w.stored("hid2").values()) == {None}
    assert w.get("/api/verdict/hid2").json()["tier_withheld"] is True


def test_a_record_on_another_listing_shows_through_the_hold(w):
    w.listing("main1", GH + "madeup-owner/shop")
    w.listing("hid3", NPM + PKG, main="main1", desc=POOL_TEXT, source="npm")
    everywhere(w, ("main1", "hid3"), "CRITICAL")
    _no_model_label(w.get("/api/verdict/hid3").text)


# ---- what the advisory files say about a package
def test_a_package_listing_keeps_its_version_facts_under_a_repository_listing(w):
    pkg = "@browserbasehq/mcp"
    w.listing("npm1", NPM + pkg, source="npm")
    alone = w.tool("npm1", version="2.1.1")["version_assessment"]
    table = w.get("/versions/npm1").json()
    page = w.get("/s/npm1").text
    assert alone["standing"] == "reported_compromised"
    assert "reported as compromised" in page and 'id="versions"' in page
    w.listing("repo1", GH + "browserbase/mcp-server-browserbase")
    w.db.add(ServerIdentity(server_id="npm1", base_key="k", identity_key="k", identity_class="merged",
                            canonical_server_id="repo1", rule="t"))
    w.db.commit()
    for sid in ("npm1", "repo1"):
        assert w.tool(sid, version="2.1.1")["version_assessment"] == alone
        assert w.get(f"/versions/{sid}").json()["versions"] == table["versions"]
        assert w.get(f"/versions/{sid}?version=2.1.1").json()["standing"] == "reported_compromised"
        merged = w.get(f"/s/{sid}").text
        assert "reported as compromised" in merged and 'id="versions"' in merged
    assert w.tool("npm1")["tier"] == "MEDIUM"                    # a note, not a rating


def test_the_version_answer_is_about_the_package_that_was_asked_for(w):
    from app import version_ratings_store as S
    npm = [k.split(":", 1)[1] for k in S.load()["packages"] if k.startswith("npm:")][:2]
    w.listing("repo1", GH + "madeup-owner/two-packages")
    for i, name in enumerate(npm):
        w.listing(f"p{i}", NPM + name, main="repo1", source="npm")
    for i, name in enumerate(npm):
        assert w.tool(f"p{i}", version="0.0.1")["version_assessment"]["package"] == name
        assert w.get(f"/versions/p{i}").json()["package"] == name


def test_a_repository_without_a_package_listing_has_no_version_facts(w):
    w.listing("repo1", GH + "browserbase/mcp-server-browserbase")
    assert w.tool("repo1", version="2.1.1")["version_assessment"]["answer"] == "no_version_data"
    assert w.client.get("/versions/repo1").status_code == 404
    assert 'id="versions"' not in w.get("/s/repo1").text


# ---- a public report needs no model score beneath it
@pytest.mark.parametrize("desc", ["Keeps project notes.", POOL_TEXT])
@pytest.mark.parametrize("tail", ["", "/tree/main/server"])
def test_a_reported_listing_without_a_model_score_shows_the_report(w, desc, tail):
    w.listing("new1", GH + REPORTED + tail, tier=None, desc=desc)
    everywhere(w, ("new1",), "CRITICAL")
    a, page = w.tool("new1"), w.get("/s/new1").text
    for text in (a["note"], page):
        assert "This rating comes from that report. Our model has not rated this listing." in text
    assert a["status"] == "assessed" and a["report"] and a["axes"] == {} and a["stale"] is False
    assert "may be out of date" not in page and "Unassayed:" not in page
    ev = w.get("/evidence/new1").json()
    assert (ev["tier"], ev["axes"]) == ("CRITICAL", [])
    assert w.get("/servers/new1/scoring-consistency").json()["status"] == "assessed"
    import importlib.util
    spec = importlib.util.spec_from_file_location("provenance_logic", os.path.join(
        _ROOT, "services", "active", "score_provenance_lineage", "logic.py"))
    logic = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(logic)
    assert logic.score_provenance_lineage(w.db, "new1")["risk_tier"] == "CRITICAL"


def test_a_report_shows_when_no_listing_of_the_server_has_a_score(w):
    w.listing("np1", NPM + "made-up-notes", source="npm", tier=None)
    w.listing("gh1", GH + REPORTED, main="np1", tier=None)
    everywhere(w, ("np1", "gh1"), "CRITICAL")
    assert "Our model has not rated this listing." in w.tool("np1")["note"]


def test_only_a_public_report_needs_no_score(w):
    for i, url in enumerate((NPM + PKG, GH + DECIDED, GH + RAISED, GH + "madeup-owner/notes")):
        w.listing(f"n{i}", url, tier=None)
        assert w.tool(f"n{i}")["status"] == "unassessed"
        assert w.sync()[f"n{i}"] == "unassessed"
    w.listing("scored", GH + REPORTED)
    assert "Our model has not rated" not in w.get("/s/scored").text


# ---- a decision below Critical and the cap of a verified organisation
CAP_WORDS = "Published by a recognised official publisher, so the label is shown no higher than Medium"


def _decide(monkeypatch, repo):
    entry = {**D.DECIDED_TIERS[RAISED], "finding": "one tool runs any command it is given"}
    monkeypatch.setitem(D.DECIDED_TIERS, repo, entry)


@pytest.mark.parametrize("model", ["MEDIUM", "HIGH"])
def test_a_decision_on_the_capped_listing_is_a_note_beside_the_cap(w, monkeypatch, model):
    _decide(monkeypatch, "microsoft/made-up")
    w.listing("ms1", GH + "microsoft/made-up", tier=model)
    everywhere_but_badge(w, ("ms1",), "MEDIUM")
    a, page = w.tool("ms1"), w.get("/s/ms1").text
    assert "report" not in a and a["capped_decision"]["tier"] == "HIGH"
    for text in (a["decision_note"], page):
        assert "agreed that one tool runs any command it is given. From that reading alone the rating would be High. " \
               + CAP_WORDS in text


def test_a_decision_on_another_listing_does_not_lift_the_cap(w, monkeypatch):
    w.listing("ms1", GH + "microsoft/made-up", tier="HIGH")
    w.listing("gh1", GH + RAISED, main="ms1")
    everywhere_but_badge(w, ("ms1",), "MEDIUM")
    assert set(w.live("gh1").values()) == {"MEDIUM"}           # answered by its main listing
    assert "From that reading alone the rating would be High." in w.get("/s/ms1").text
    assert GH + RAISED in w.tool("gh1")["decision_note"]


@pytest.mark.parametrize("other", [GH + DECIDED, GH + REPORTED, NPM + PKG])
def test_a_critical_record_shows_through_the_cap(w, other):
    w.listing("ms1", GH + "microsoft/made-up", tier="HIGH")
    w.listing("x1", other, main="ms1")
    everywhere(w, ("ms1", "x1"), "CRITICAL")
    assert "decision_note" not in w.tool("ms1")


def test_a_decision_the_model_has_moved_away_from_leaves_no_note(w, monkeypatch):
    _decide(monkeypatch, "microsoft/made-up")
    w.listing("ms1", GH + "microsoft/made-up", tier="LOW")
    w.listing("ms2", GH + "microsoft/other", tier="HIGH")
    assert all("decision_note" not in w.tool(s) for s in ("ms1", "ms2"))
