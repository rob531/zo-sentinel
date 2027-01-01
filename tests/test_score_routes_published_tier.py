"""Per-server score routes answer the tier the public page publishes.

overall_risk on /export/{id}, /servers/{id}/risk_axes, /axis-scores/summary/{id} and
/servers/{id}/axis-scores-summary is the published tier; the model's own label is in
model_overall_risk. /verdict/{id}/detail states that one tier too, in every tier field, and names any
CRITICAL axis in fields of its own. Servers whose rating is withheld stay withheld. The dry-run tool lists what changes.
"""
import csv
import importlib.util
import io
import json
import os
from datetime import datetime
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import axis_scores_query_api
import decided_rating_changes as DRC
import server_axis_scores_summary_router
import server_risk_axes_api
import verdict_axis_detail_api
import verdict_export_router
from app import public_pages
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

REPORTED = "https://github.com/kendallwashington77/mcp-server-aster-dex"
DECIDED = "https://github.com/example-owner/example-decided-mcp"
CAPPED = "https://github.com/stripe/agent-toolkit"
AXES = {"auth_strength": "STRONG", "capability_breadth": "NARROW", "data_sensitivity": "INTERNAL",
        "network_egress": "NONE", "maintainer_trust": "INDIVIDUAL", "exploit_surface": "LIMITED"}
NO_ANSWERS = {**dict.fromkeys(AXES, "UNKNOWN"), "maintainer_trust": "UNKNOWN_AUTHOR"}
# server: (url, model label, registry tier, axes)
SERVERS = {
    "reported": (REPORTED, "LOW", "CRITICAL", AXES),
    "decided": (DECIDED, "MEDIUM", "HIGH", AXES),
    "capped": (CAPPED, "HIGH", "MEDIUM", AXES),
    "plain": ("https://plain.example.net/mcp", "HIGH", "HIGH", AXES),
    "thin": ("https://thin.example.net/mcp", "MEDIUM", "UNRATED", NO_ANSWERS),
    "x402-pay": ("https://pay.example.net/mcp", "HIGH", "HIGH", AXES),
    "axis-critical": ("https://axis.example.net/mcp", "HIGH", "HIGH", {**AXES, "data_sensitivity": "CRITICAL"}),
}
PUBLISHED = {"reported": ("CRITICAL", "LOW"), "decided": ("HIGH", "MEDIUM"), "capped": ("MEDIUM", "HIGH"),
             "plain": ("HIGH", "HIGH"), "thin": (None, None), "x402-pay": (None, None)}


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_MODEL_VERSION_ORDER", "IDENTITY_RESOLVE"):
        monkeypatch.delenv(k, raising=False)
    for k in ("UNRATED_DISPLAY", "VERSION_AWARE_RATING", DRC.ENV_SWITCH, DRC.ENV_TIERS):
        monkeypatch.setenv(k, "1")
    monkeypatch.setitem(DRC.DECIDED_TIERS, "example-owner/example-decided-mcp", {
        "date": "2026-12-31", "url": DECIDED, "finding": "f", "decision_id": "RC-TEST", "pinned": "0" * 40,
        "tier": "HIGH", "old_tier": "MEDIUM", "direction": "raise", "server_id": "decided", "marker": "m"})
    e = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    n = 0
    with sessionmaker(bind=e)() as s:
        for sid, (url, label, stored, axes) in SERVERS.items():
            s.add(McpServerRegistry(server_id=sid, name=sid, url=url, risk_tier=stored,
                                    description="Looks up the weather with an API key."))
            for ax, lab in {"overall_risk": label, **axes}.items():
                n += 1
                s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, label=lab, label_index=1, p_top=.9,
                                      p_critical=.1, p_danger=.2, escalated=False, model_version="v5",
                                      scored_at=datetime(2026, 12, 1)))
        s.commit()
    yield e
    e.dispose()


@pytest.fixture()
def db(eng):
    with sessionmaker(bind=eng)() as s:
        yield s


@pytest.fixture()
def client(db):
    app = FastAPI()
    for m in (axis_scores_query_api, server_axis_scores_summary_router, server_risk_axes_api,
              verdict_axis_detail_api, verdict_export_router):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _get(c, path):
    r = c.get(path)
    assert r.status_code == 200, r.text
    return r


def answers(c, sid) -> dict:
    """{route: (overall row or None, model_overall_risk, number of axis rows)}"""
    out = {}
    j = _get(c, f"/servers/{sid}/risk_axes").json()
    out["risk_axes"] = (j["axes"].get("overall_risk"), j.get("model_overall_risk"), len(j["axes"]))
    for name, path, key in (("summary", f"/axis-scores/summary/{sid}", "rows"),
                            ("axis_summary", f"/servers/{sid}/axis-scores-summary", "axes")):
        j = _get(c, path).json()
        out[name] = (next((r for r in j[key] if r["axis_name"] == "overall_risk"), None),
                     j.get("model_overall_risk"), len(j[key]))
    rows = list(csv.DictReader(io.StringIO(_get(c, f"/export/{sid}").text)))
    row = next((r for r in rows if r["axis_name"] == "overall_risk"), None)
    out["export"] = (row, (row or {}).get("model_overall_risk") or None, len(rows))
    return out


@pytest.mark.parametrize("sid", PUBLISHED)
def test_every_score_route_answers_the_published_tier(client, db, sid):
    tier, model = PUBLISHED[sid]
    page = public_pages.load_public_view(db, sid)
    assert (None if page["held_back"] else page["tier"]) == tier
    for route, (row, model_label, count) in answers(client, sid).items():
        assert (row["label"] if row else None) == tier, (route, row)
        assert model_label == model, route
        assert count == (0 if sid == "x402-pay" else 6 if tier is None else 7), route


def test_model_figures_are_not_shown_beside_a_tier_a_record_sets(client):
    for sid, shown in (("reported", False), ("decided", False), ("capped", True), ("plain", True)):
        for route, (row, _, _) in answers(client, sid).items():
            assert (row["p_top"] not in (None, "")) is shown, (sid, route, row)


def test_a_record_shows_while_the_registry_still_says_unrated(client, db):
    db.get(McpServerRegistry, "reported").risk_tier = "UNRATED"
    db.get(McpServerRegistry, "plain").risk_tier = "UNRATED"
    db.commit()
    assert {r[0]["label"] for r in answers(client, "reported").values()} == {"CRITICAL"}
    assert {(r[0], r[1]) for r in answers(client, "plain").values()} == {(None, None)}


def test_an_older_rule_version_keeps_the_published_tier(client, db):
    db.add(McpLlmAxisScore(id=999, server_id="plain", axis_name="overall_risk", label="LOW", p_top=.7,
                           model_version="v3", decision_rule_version="r1", scored_at=datetime(2026, 10, 1)))
    db.commit()
    j = _get(client, "/servers/plain/risk_axes?version=r1").json()
    assert j["axes"]["overall_risk"]["label"] == "HIGH" and j["axes"]["overall_risk"]["p_top"] is None
    assert j["model_overall_risk"] == "LOW"


@pytest.mark.parametrize("sid", ["reported", "decided", "capped", "plain"])
@pytest.mark.parametrize("stored", ["LOW", None])
def test_detail_states_one_tier(client, db, sid, stored):
    db.get(McpServerRegistry, sid).risk_tier = stored
    db.commit()
    tier, model = PUBLISHED[sid]
    j = _get(client, f"/verdict/{sid}/detail").json()
    assert {j["risk_tier"], j["verdict"], j["derived"]["published_overall_risk"],
            j["axes"]["overall_risk"]["label"]} == {tier}, j
    assert j["derived"]["model_overall_risk"] == model


def _tiers(j) -> tuple:
    return j["verdict"], j["risk_tier"], j["derived"]["published_overall_risk"]


def test_detail_names_a_critical_axis_beside_the_published_tier(client, db):
    j = _get(client, "/verdict/axis-critical/detail").json()
    assert _tiers(j) == ("HIGH",) * 3 and public_pages.load_public_view(db, "axis-critical")["tier"] == "HIGH"
    assert j["derived"]["any_axis_critical"] is True and j["derived"]["critical_axes"] == ["data_sensitivity"]
    assert j["axes"]["data_sensitivity"]["label"] == "CRITICAL"


@pytest.mark.parametrize("sid", ["plain", "reported"])
def test_detail_without_a_critical_axis(client, sid):
    j = _get(client, f"/verdict/{sid}/detail").json()     # reported: the overall tier is not an axis finding
    assert _tiers(j) == (PUBLISHED[sid][0],) * 3
    assert j["derived"]["any_axis_critical"] is False and j["derived"]["critical_axes"] == []


def _floor_url():
    import version_floors as VF
    name = next(n for (eco, n), v in VF.FLOORS.items() if eco == "npm" and v["state"] in VF.FINDINGS)
    return "https://www.npmjs.com/package/" + name


RECORDS = {"public_report": REPORTED, "version_floor": _floor_url(),
           "own_review": "https://github.com/" + next(iter(DRC.DECIDED))}


def _all_five(j) -> set:
    return {*_tiers(j), j["axes"]["overall_risk"]["label"]}


@pytest.mark.parametrize("kind", RECORDS)
@pytest.mark.parametrize("model,stored", [("LOW", "LOW"), ("MEDIUM", None), ("CRITICAL", "CRITICAL")])
def test_a_critical_record_is_critical_in_every_tier_field(client, db, monkeypatch, kind, model, stored):
    monkeypatch.setenv("VERSION_AWARE_RATING", "1")
    reg = db.get(McpServerRegistry, "plain")
    reg.url, reg.risk_tier = RECORDS[kind], stored
    db.query(McpLlmAxisScore).filter_by(server_id="plain", axis_name="overall_risk").update({"label": model})
    db.commit()
    page = public_pages.load_public_view(db, "plain")
    assert page["tier"] == "CRITICAL" and (page["report"].get("kind") or "public_report") == kind
    assert _all_five(_get(client, "/verdict/plain/detail").json()) == {"CRITICAL"}


def test_the_api_description_says_what_the_tier_is(client):
    api = client.get("/openapi.json").json()
    route = api["paths"]["/verdict/{server_id}/detail"]["get"]["description"]
    fields = api["components"]["schemas"]
    said = [route] + [fields["VerdictAxisDetailResponse"]["properties"][k]["description"]
                      for k in ("risk_tier", "verdict")]
    said.append(fields["DerivedFields"]["properties"]["published_overall_risk"]["description"])
    for text in said:
        assert "published overall rating" in text and "public page" in text, text
    for k in ("any_axis_critical", "critical_axes"):
        assert "not a rating" in fields["DerivedFields"]["properties"][k]["description"]


def test_detail_has_no_tier_when_the_page_has_none(client, db):
    db.query(McpLlmAxisScore).filter_by(server_id="plain", axis_name="overall_risk").delete()
    db.commit()
    assert public_pages.load_public_view(db, "plain")["tier"] is None
    assert _tiers(_get(client, "/verdict/plain/detail").json()) == (None,) * 3


def test_detail_keeps_the_withholding(client):
    j = _get(client, "/verdict/thin/detail").json()
    assert j["risk_tier"] == j["verdict"] == "UNRATED" and "MEDIUM" not in json.dumps(j)
    j = _get(client, "/verdict/x402-pay/detail").json()
    assert _tiers(j) == (None,) * 3 and j["axes"] == {} and "HIGH" not in json.dumps(j)
    assert j["derived"]["any_axis_critical"] is None and j["derived"]["critical_axes"] is None


ROUTES = {"risk_axes": "/servers/{}/risk_axes", "summary": "/axis-scores/summary/{}",
          "axis_summary": "/servers/{}/axis-scores-summary", "export": "/export/{}"}


def _asked(c, route, sid):
    """The id the caller asked for, when the answer is the main listing's."""
    r = _get(c, ROUTES[route].format(sid))
    return r.headers.get("X-Requested-Server-Id") if route == "export" else r.json().get("requested_server_id")


@pytest.fixture()
def duplicates(db):
    """dup and pay-dup are second listings of `decided`, each with a MEDIUM row of its own."""
    for i, (sid, desc) in enumerate((("dup", "Looks up the weather."), ("pay-dup", "Agent payments for MCP"))):
        db.add(McpServerRegistry(server_id=sid, name=sid, url=f"https://{sid}.example.net/x", description=desc,
                                 risk_tier="MEDIUM"))
        for j, (ax, lab) in enumerate({"overall_risk": "MEDIUM", **AXES}.items()):
            db.add(McpLlmAxisScore(id=900 + 10 * i + j, server_id=sid, axis_name=ax, label=lab, p_top=.5,
                                   model_version="v5", scored_at=datetime(2026, 12, 2)))
        db.add(ServerIdentity(server_id=sid, base_key="b", identity_key=sid, identity_class="repo", rule="t",
                              canonical_server_id="decided"))
    db.commit()


@pytest.mark.parametrize("route", ROUTES)
def test_a_duplicate_answers_the_main_listings_published_tier(client, duplicates, route):
    dup, main = answers(client, "dup")[route], answers(client, "decided")[route]
    assert dup == main and dup[0]["label"] == "HIGH"


@pytest.mark.parametrize("route", ROUTES)
def test_the_requested_id_stays_visible(client, duplicates, route):
    assert _asked(client, route, "dup") == "dup"
    assert _asked(client, route, "decided") is None


@pytest.mark.parametrize("route", ROUTES)
def test_a_held_back_duplicate_answers_as_itself(client, db, duplicates, route):
    """The record on its main listing states its tier too; nothing of the model's shows."""
    row, model, count = answers(client, "pay-dup")[route]
    assert (row["label"], model, count) == ("HIGH", None, 1) and row["p_top"] in (None, "")
    assert _asked(client, route, "pay-dup") is None
    db.get(ServerIdentity, "pay-dup").canonical_server_id = "plain"      # a main listing without a record
    db.commit()
    assert answers(client, "pay-dup")[route] == (None, None, 0)
    assert _asked(client, route, "pay-dup") is None


@pytest.mark.parametrize("route", ROUTES)
def test_identity_off_answers_per_listing(client, duplicates, monkeypatch, route):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    row, model, count = answers(client, "dup")[route]
    assert (row["label"], model, count) == ("MEDIUM", "MEDIUM", 7)
    assert _asked(client, route, "dup") is None


def _tool():
    path = Path(__file__).resolve().parents[1] / "tools" / "evidence" / "published_tier_dry_run.py"
    spec = importlib.util.spec_from_file_location("published_tier_dry_run", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dry_run_lists_exactly_the_listings_that_change(eng, db, client, tmp_path, monkeypatch, capsys):
    db.add(McpServerRegistry(server_id="reported-alias", name="second listing", url="https://a.example.net/x"))
    db.add(ServerIdentity(server_id="reported-alias", base_key="b", identity_key="k", identity_class="repo",
                          rule="t", canonical_server_id="reported"))
    db.commit()
    tool, out = _tool(), tmp_path / "out.jsonl"
    for k in tool.SWITCHES:                       # main() fills unset ones: let monkeypatch restore them
        monkeypatch.setenv(k, os.environ.get(k, ""))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    before = (tmp_path / "t.db").read_bytes()
    assert tool.main(["--out", str(out), "--batch", "2"]) == 0
    assert (tmp_path / "t.db").read_bytes() == before
    totals = json.loads(capsys.readouterr().out)
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    score = {r["server_id"]: r for r in rows if r["surface"] == "score_routes"}
    assert {s: (r["answer_before"], r["answer_after"], r["rule"]) for s, r in score.items()} == {
        "reported": ("LOW", "CRITICAL", "public_report"),
        "reported-alias": ("LOW", "CRITICAL", "duplicate_of_main"),
        "decided": ("MEDIUM", "HIGH", "decided_tier"),
        "capped": ("HIGH", "MEDIUM", "publisher_cap")}
    detail = {(r["server_id"], r["surface"]): r for r in rows if r["surface"].startswith("detail.")}
    assert {s for s, _ in detail} == {*score, "axis-critical"}
    line = detail["axis-critical", "detail.risk_tier"]
    assert (line["answer_before"], line["answer_after"]) == ("CRITICAL", "HIGH")
    assert (line["rule"], line["tier_rule"]) == ("detail_fields_disagreed", "page_tier")
    assert {r["server_id"]: r["page_tier"] for r in rows} == {
        "reported": "CRITICAL", "reported-alias": "CRITICAL", "decided": "HIGH", "capped": "MEDIUM",
        "axis-critical": "HIGH"}
    assert totals["off_page"] == 0 and totals["critical_records"] == {"checked": 1, "not_scored": 0, "flagged": []}
    assert line["critical_axes"] == ["data_sensitivity"] and ("axis-critical", "detail.verdict") not in detail
    assert detail["capped", "detail.risk_tier"]["rule"] == "detail_fields_disagreed"
    assert score["reported-alias"]["answers_as"] == "reported"
    assert score["reported-alias"]["main_rule"] == "public_report"
    assert score["reported-alias"]["record"] == score["reported"]["record"]
    assert score["reported"]["record"]["source"] == "StepSecurity"
    assert score["decided"]["record"]["decision_id"] == "RC-TEST" and score["decided"]["url"] == DECIDED
    assert totals["off_record"] == 0 and totals["listings_changed"] == 5
    assert totals["detail_fields_disagree"]["after"] == 0 < totals["detail_fields_disagree"]["before"]
    assert totals["changes_per_surface_and_rule"]["score_routes|public_report"] == 1
    assert totals["changes_per_surface_and_rule"]["score_routes|duplicate_of_main"] == 1
    assert totals["listings_read"] == len(SERVERS) + 1
    for sid, r in score.items():                  # "after" is what the routes serve
        assert {a[0]["label"] for a in answers(client, sid).values()} == {r["answer_after"]}


def _totals(tool, tmp_path, monkeypatch, capsys) -> tuple:
    for k in tool.SWITCHES:
        monkeypatch.setenv(k, os.environ.get(k, ""))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    code = tool.main(["--out", str(tmp_path / "o.jsonl")])
    return code, json.loads(capsys.readouterr().out)


def test_dry_run_fails_when_an_answer_is_not_the_pages(eng, tmp_path, monkeypatch, capsys):
    tool, real = _tool(), public_pages.load_public_view

    def other(db, sid):
        view = real(db, sid)
        return {**view, "tier": "LOW"} if sid == "axis-critical" else view
    monkeypatch.setattr(public_pages, "load_public_view", other)
    code, totals = _totals(tool, tmp_path, monkeypatch, capsys)
    assert code == 1 and totals["off_page"] > 0 and totals["off_record"] == 0
    rows = [json.loads(x) for x in (tmp_path / "o.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["server_id"] for r in rows if r.get("off_page")} == {"axis-critical"}


def test_dry_run_checks_every_critical_record_and_flags_one_that_is_not_shown(
        eng, db, tmp_path, monkeypatch, capsys):
    """A second listing with a record of its own, behind a main listing without one; a held-back one; and
    one without a score."""
    from app import rating_view
    db.add(McpServerRegistry(server_id="unscored", name="u", url=REPORTED, risk_tier="unassessed"))
    db.add(McpServerRegistry(server_id="rec-dup", name="d", url=REPORTED, risk_tier="LOW"))
    db.add(ServerIdentity(server_id="rec-dup", base_key="b", identity_key="k", identity_class="repo", rule="t",
                          canonical_server_id="plain"))
    db.get(McpServerRegistry, "x402-pay").url = REPORTED
    db.commit()
    code, totals = _totals(_tool(), tmp_path, monkeypatch, capsys)
    assert code == 0 and totals["critical_records"] == {"checked": 4, "not_scored": 0, "flagged": []}
    assert totals["off_page"] == totals["off_record"] == totals["detail_fields_disagree"]["after"] == 0
    rows = [json.loads(x) for x in (tmp_path / "o.jsonl").read_text(encoding="utf-8").splitlines()]
    after = {}
    for r in rows:
        after.setdefault(r["server_id"], set()).add((r["answer_after"], r["page_tier"]))
    for sid in ("plain", "rec-dup", "x402-pay", "unscored"):
        assert after[sid] == {("CRITICAL", "CRITICAL")}, sid

    real = rating_view.other_records
    monkeypatch.setattr(rating_view, "other_records", lambda d, ids: {})
    monkeypatch.setattr(rating_view, "record_row", lambda sid, overall: rating_view.published_row(
        McpLlmAxisScore(server_id=sid, axis_name="overall_risk"), {**overall, "tier": None}))
    code, totals = _totals(_tool(), tmp_path, monkeypatch, capsys)
    monkeypatch.setattr(rating_view, "other_records", real)
    flagged = {r["server_id"]: r["reason"] for r in totals["critical_records"]["flagged"]}
    assert code == 1 and flagged == {"rec-dup": "main_listing_answers", "x402-pay": "held_back",
                                     "unscored": "no_overall_label"}


def test_dry_run_session_refuses_writes(eng, tmp_path):
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError
    s = _tool().read_only_session(f"sqlite:///{tmp_path}/t.db")
    with pytest.raises(OperationalError):
        s.execute(text("DELETE FROM mcp_server_registry"))
    s.close()
