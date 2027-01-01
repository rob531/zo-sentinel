"""A change the rating-change gate decided shows CRITICAL as our own review only when switched on,
only from a live table, and it undoes."""
import importlib.util
import json
from pathlib import Path

import pytest

import decided_rating_changes as D
import trust_gating_override as T
from app import public_pages as P
from tests.test_registry_tier_follows_served import B, row

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "fe8fb733582cf70a016d4b0bc097dff59af9d3f0"
URL = "https://github.com/automatesh/qlik-cloud-mcp"
SID = "4235fc112bdc7409"


def _importer():
    spec = importlib.util.spec_from_file_location("decided_changes_import", ROOT / "tools/evidence/decided_changes_import.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


I = _importer()


def table_row(**over):
    r = {"decision_id": "RC-20261224-5219ba3c0b", "server_id": SID, "locator": "github:automatesh/qlik-cloud-mcp",
         "name": "automatesh/qlik-cloud-mcp", "old_tier": "HIGH", "tier": "CRITICAL", "direction": "raise",
         "basis": "own_code_read", "finding_class": "malicious_install",
         "finding": "Its install step downloads a program from an unrelated GitHub account with certificate "
                    "checks off, saves it under a hidden name, and runs it in the background.",
         "evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json#L9", "fact": "package.json line 9",
                       "pinned": COMMIT, "marker": "-o /tmp/.sshd"}],
         "report_url": None, "decided_at": "2026-12-24T15:45:00Z"}
    r.update(over)
    return r


def table(rows, live=True):
    return {"schema": "decided-rating-changes/0.1", "generated_at": "2026-12-24T15:45:00Z", "live": live,
            "ledger_head": "a" * 64, "entries": rows if live else [], "would_apply": [] if live else rows}


@pytest.fixture
def loaded(monkeypatch):
    decided, tiers, head, skipped = I.build(table([table_row()]))
    assert not skipped and not tiers
    monkeypatch.setattr(D, "DECIDED", decided)
    return decided


def test_every_shipped_entry_is_a_gate_decision_in_the_refresh_tools_shape():
    assert D.LEDGER_HEAD is None or len(D.LEDGER_HEAD) == 64
    for repo, e in D.DECIDED.items():
        assert repo == repo.lower() and repo.count("/") == 1
        assert I._DECISION.match(e["decision_id"]) and I._SHA.match(e["pinned"]) and I._ID.match(e["server_id"])
        assert e["url"].lower().startswith(f"https://github.com/{repo}/blob/{e['pinned']}/")
        assert 4 <= len(e["marker"]) <= 300 and not any(w in e["finding"].lower() for w in I.BANNED)
    assert "decided_rating_changes.py" in (ROOT / "Dockerfile").read_text()


def test_the_checked_in_file_and_fly_agree(monkeypatch):
    monkeypatch.delenv(D.ENV_SWITCH, raising=False)
    fly_on = 'RATING_CHANGE_GATE = "1"' in (ROOT / "fly.toml").read_text()
    assert D.enabled() is fly_on


def test_off_nothing_changes_even_with_entries(loaded, monkeypatch):
    monkeypatch.setenv(D.ENV_SWITCH, "0")
    assert D.server_ids() == frozenset()
    assert T.reported(URL) is None and SID not in T.reported_server_ids()
    assert T.trust_gate(URL, "qlik", {"overall_risk": "HIGH"})["published_overall_risk"] == "HIGH"


def test_on_the_listing_is_critical_and_says_it_is_our_review(loaded, monkeypatch):
    monkeypatch.setenv(D.ENV_SWITCH, "1")
    g = T.trust_gate(URL, "qlik", {"overall_risk": "HIGH", "maintainer_trust": "ESTABLISHED"})
    assert g["published_overall_risk"] == "CRITICAL" and g["report"]["kind"] == "own_review"
    assert g["report"]["decision_id"] == "RC-20261224-5219ba3c0b" and COMMIT in g["report"]["url"]
    view = {"report": g["report"], "model_tier": "HIGH", "tier": "CRITICAL"}
    assert P.tier_phrase(view) == "Rated from an AI check of its public files"
    note = P.report_note(view)
    assert note.startswith("Two different AI models, the second without seeing the first's verdict, read the "
                           "linked public file on 24 December 2026 and agreed that its install step")
    assert "Critical means the file as written hides what it does or points to, or fetches, runs or " \
           "collects something the listing leaves out." in note
    assert note.endswith("until re-checked after a file or model change. Our model estimated High from the listing alone.")
    assert g["display_label"] == "Rated from an AI check of its public files, 2026-12-24"
    assert "our review" not in note.lower() and "found that" not in note
    assert not any(w in note.lower() for w in I.BANNED) and "security report" not in g["display_label"]
    assert SID in T.reported_server_ids()
    assert B.plan_row(*row(url=URL, name="qlik", overall="HIGH", current="HIGH"))[1] == ("s1", "HIGH", "CRITICAL")
    # exact repository only; an unrated listing stays unrated
    assert T.reported(URL + "-fork") is None and T.reported("https://github.com/automatesh") is None
    assert T.trust_gate(URL, "qlik", {})["published_overall_risk"] != "CRITICAL"


def test_a_table_that_is_not_live_publishes_nothing():
    decided, _, _, skipped = I.build(table([table_row()], live=False))
    assert decided == {} and skipped == []
    bad = table([table_row()], live=False)
    bad["entries"] = bad["would_apply"]
    with pytest.raises(ValueError):
        I.build(bad)


@pytest.mark.parametrize("over", [
    {"tier": "HIGH"}, {"direction": "lower"}, {"tier": "SEVERE"}, {"basis": "public_report"},
    {"locator": "npm:qlik-cloud-mcp"}, {"locator": "github:automatesh/qlik-cloud-mcp/extra"},
    {"server_id": "not hex"}, {"decision_id": "x"}, {"decided_at": None},
    {"finding": "Its install step is malicious and runs a hidden program."},
    {"finding": "Its install step <script>alert(1)</script> runs a program."},
    {"evidence": [{"url": f"{URL}/blob/HEAD/package.json", "pinned": COMMIT, "marker": "m"}]},
    {"evidence": [{"url": f"https://github.com/other/repo/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": "m"}]},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT}]},
    {"evidence": []},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT[:12]}/package.json", "pinned": COMMIT[:12], "marker": "-o /tmp/.sshd"}]},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": "  ab  "}]},          # too short once trimmed
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": "two\nlines"}]},
])
def test_rows_this_site_cannot_publish_are_left_out(over):
    decided, tiers, _, skipped = I.build(table([table_row(**over)]))
    assert decided == {} and tiers == {} and len(skipped) == 1


def test_import_writes_the_block_and_an_empty_table_undoes_it(tmp_path, capsys):
    mod = tmp_path / "decided_rating_changes.py"
    mod.write_text((ROOT / "decided_rating_changes.py").read_text())
    t = tmp_path / "t.json"
    t.write_text(json.dumps(table([table_row()])))
    assert I.main(["--table", str(t), "--module", str(mod)]) == 0          # report only
    assert mod.read_text() == (ROOT / "decided_rating_changes.py").read_text()
    assert I.main(["--table", str(t), "--module", str(mod), "--write"]) == 0
    ns = {"__file__": str(mod)}
    exec(compile(mod.read_text(), str(mod), "exec"), ns)
    assert ns["DECIDED"]["automatesh/qlik-cloud-mcp"]["pinned"] == COMMIT and ns["LEDGER_HEAD"] == "a" * 64
    t.write_text(json.dumps(table([])))                                     # the revert, re-imported
    assert I.main(["--table", str(t), "--module", str(mod), "--write"]) == 0
    ns = {"__file__": str(mod)}
    exec(compile(mod.read_text(), str(mod), "exec"), ns)
    assert ns["DECIDED"] == {}
    t.write_text("{}")
    assert I.main(["--table", str(t), "--module", str(mod), "--write"]) == 3


# ------------------------------------------------------------ lowered and non-Critical raised tiers
def lowered(**over):
    r = table_row(decision_id="RC-20261225-0123456789", server_id="aaaabbbbccccdddd", locator="github:someone/catalogue-reader",
                  old_tier="HIGH", tier="MEDIUM", direction="lower", finding_class="narrow_stated_scope",
                  finding="The server only reads one public catalogue and has no tool that writes or runs anything.",
                  evidence=[{"url": f"https://github.com/someone/catalogue-reader/blob/{COMMIT}/server.py",
                             "pinned": COMMIT, "marker": "@mcp.tool()"}])
    r.update(over)
    return r


LURL = "https://github.com/someone/catalogue-reader"


@pytest.fixture
def tiers(monkeypatch):
    _, t, _, skipped = I.build(table([lowered()]))
    assert not skipped and t["someone/catalogue-reader"]["tier"] == "MEDIUM"
    monkeypatch.setattr(D, "DECIDED_TIERS", t)
    monkeypatch.setenv(D.ENV_SWITCH, "1")
    return t


def test_other_tiers_show_only_with_their_own_switch(monkeypatch):
    """Decided rows below Critical are on since 2026-12-28 (file and Fly). With the switch set off
    none of them reaches a tier or the list of listings the hourly sync revisits."""
    monkeypatch.delenv(D.ENV_TIERS, raising=False)
    assert D._switch(D.ENV_TIERS, D.TIERS_SWITCH_FILE) is True
    assert 'RATING_CHANGE_GATE_TIERS = "1"' in (ROOT / "fly.toml").read_text()
    repo, row = next(iter(D.DECIDED_TIERS.items()))
    assert D.tier_for(repo, row["old_tier"])["tier"] == row["tier"] and row["server_id"] in D.server_ids()
    monkeypatch.setenv(D.ENV_TIERS, "0")
    for repo, row in D.DECIDED_TIERS.items():
        assert D.tier_for(repo, row["old_tier"]) is None
        assert row["server_id"] not in D.server_ids()


def test_a_decided_lowering_changes_nothing_until_its_own_switch(tiers, monkeypatch):
    monkeypatch.setenv(D.ENV_TIERS, "0")
    g = T.trust_gate(LURL, "catalogue", {"overall_risk": "HIGH"})
    assert g["published_overall_risk"] == "HIGH" and g["report"] is None
    assert "aaaabbbbccccdddd" not in T.reported_server_ids()
    monkeypatch.setenv(D.ENV_TIERS, "1")
    monkeypatch.setenv(D.ENV_SWITCH, "0")           # the main switch is needed too
    assert T.trust_gate(LURL, "catalogue", {"overall_risk": "HIGH"})["published_overall_risk"] == "HIGH"


def test_on_a_lowering_shows_with_its_own_wording_and_only_against_the_tier_it_was_decided_for(tiers, monkeypatch):
    monkeypatch.setenv(D.ENV_TIERS, "1")
    g = T.trust_gate(LURL, "catalogue", {"overall_risk": "HIGH"})
    assert g["published_overall_risk"] == "MEDIUM" and g["report"]["kind"] == "decided_tier" and not g["capped"]
    view = {"report": g["report"], "model_tier": "HIGH", "tier": "MEDIUM"}
    note = P.report_note(view)
    assert P.tier_phrase(view) == "Rated from an AI check of its code"
    assert note.startswith("Two AI models from different vendors, neither seeing the other's verdict, read the linked")
    assert "A lower rating does not mean the code is free of risk." in note
    assert "until re-checked after a code or model change" in note and note.endswith("estimated High from the listing alone.")
    assert g["display"] if "display" in g else True
    up = dict(g["report"], direction="raise", tier="HIGH", old_tier="MEDIUM")
    raised = P.report_note({"report": up, "model_tier": "MEDIUM", "tier": "HIGH"})
    assert raised.startswith("Two different AI models, the second without seeing the first's verdict, read the linked")
    assert "High means the code can do consequential things as written, not that anyone did something wrong." in raised
    for text in (note, raised):                     # the reading is described, never the maintainer
        assert not any(w in text.lower() for w in ("our review", "independent readers", "by design", "malicious", "compromised"))
    assert "aaaabbbbccccdddd" in T.reported_server_ids()
    assert B.plan_row(*row(url=LURL, name="catalogue", overall="HIGH", current="HIGH"))[1] == ("s1", "HIGH", "MEDIUM")
    for other in ("CRITICAL", "MEDIUM", "LOW"):     # the model moved: the decision no longer applies
        g2 = T.trust_gate(LURL, "catalogue", {"overall_risk": other})
        assert g2["published_overall_risk"] == other and g2["report"] is None
    assert T.trust_gate(LURL + "-x", "catalogue", {"overall_risk": "HIGH"})["report"] is None


def test_a_lowering_never_touches_a_reported_listing_or_an_impersonation(tiers, monkeypatch):
    monkeypatch.setenv(D.ENV_TIERS, "1")
    named = sorted(T._MIOU_REPOS)[0]
    monkeypatch.setattr(D, "DECIDED_TIERS", {named: dict(tiers["someone/catalogue-reader"], old_tier="HIGH", tier="LOW")})
    g = T.trust_gate(f"https://github.com/{named}", named, {"overall_risk": "HIGH"})
    assert g["published_overall_risk"] == "CRITICAL" and g["report"].get("kind") != "decided_tier"
    monkeypatch.setattr(D, "DECIDED_TIERS", {"someone/stripe": dict(tiers["someone/catalogue-reader"])})
    g = T.trust_gate("https://github.com/someone/stripe", "Stripe", {"overall_risk": "HIGH"})
    if g["masquerade_flag"]:
        assert g["published_overall_risk"] == "HIGH" and g["report"] is None


def test_a_decided_raise_below_critical_shows_and_has_no_safety_sentence(tiers, monkeypatch):
    monkeypatch.setenv(D.ENV_TIERS, "1")
    _, t, _, _ = I.build(table([lowered(old_tier="MEDIUM", tier="HIGH", direction="raise")]))
    monkeypatch.setattr(D, "DECIDED_TIERS", t)
    g = T.trust_gate(LURL, "catalogue", {"overall_risk": "MEDIUM"})
    assert g["published_overall_risk"] == "HIGH" and g["report"]["direction"] == "raise"
    assert "not a finding that it is safe" not in P.report_note({"report": g["report"], "model_tier": "MEDIUM", "tier": "HIGH"})


@pytest.mark.parametrize("label", ["ESTABLISHED", "VERIFIED"])
@pytest.mark.parametrize("model", ["MEDIUM", "HIGH"])
def test_a_code_reading_outranks_a_cap_that_rests_only_on_the_models_maintainer_label(tiers, monkeypatch, label, model):
    """Agreed 2026-12-28 (CAP-VS-CODE-20261228). The decision is matched against the tier shown
    before it, after any cap, so a listing the model calls High and the cap holds at Medium is
    raised by a Medium-to-High decision too."""
    monkeypatch.setenv(D.ENV_TIERS, "1")
    _, t, _, _ = I.build(table([lowered(old_tier="MEDIUM", tier="HIGH", direction="raise")]))
    monkeypatch.setattr(D, "DECIDED_TIERS", t)
    g = T.trust_gate(LURL, "catalogue", {"overall_risk": model, "maintainer_trust": label})
    assert g["published_overall_risk"] == "HIGH" and g["report"]["kind"] == "decided_tier" and not g["capped"]
    assert g["trust_basis"] == "model_maintainer_" + label.lower()      # still reported, no longer applied
    # without a decision the cap holds as before
    monkeypatch.setattr(D, "DECIDED_TIERS", {})
    g = T.trust_gate(LURL, "catalogue", {"overall_risk": "HIGH", "maintainer_trust": label})
    assert g["published_overall_risk"] == "MEDIUM" and g["capped"] and g["report"] is None


@pytest.mark.parametrize("model", ["MEDIUM", "HIGH"])
def test_a_verified_publishers_cap_is_not_lifted_by_a_decided_raise(tiers, monkeypatch, model):
    monkeypatch.setenv(D.ENV_TIERS, "1")
    url = "https://github.com/microsoft/catalogue-reader"
    row = dict(tiers["someone/catalogue-reader"], old_tier="MEDIUM", tier="HIGH", direction="raise")
    monkeypatch.setattr(D, "DECIDED_TIERS", {"microsoft/catalogue-reader": row})
    g = T.trust_gate(url, "catalogue", {"overall_risk": model})
    assert g["trust_basis"] == "verified_publisher:github_org"
    assert g["published_overall_risk"] == "MEDIUM" and g["report"] is None


def test_two_listings_of_one_repository_share_one_row_unless_they_disagree():
    up = dict(old_tier="MEDIUM", tier="HIGH", direction="raise")
    _, t, _, skipped = I.build(table([lowered(**up), lowered(server_id="ffff000011112222", **up)]))
    assert len(t) == 1 and any("second listing" in why for _, why in skipped)
    with pytest.raises(ValueError):
        I.build(table([lowered(**up), lowered(server_id="ffff000011112222")]))


def test_an_indented_marker_line_is_carried_trimmed():
    r = table_row()
    r["evidence"][0]["marker"] = "    " + r["evidence"][0]["marker"] + "  "
    decided, _, _, skipped = I.build(table([r]))
    assert not skipped and len(decided) == 1
    assert next(iter(decided.values()))["marker"] == r["evidence"][0]["marker"].strip()


def test_a_repository_that_is_no_longer_public_keeps_its_rating_and_says_so(monkeypatch):
    # Rating judge's ruling of 2026-12-30: both stay Critical and the page gains one fixed line with
    # the date of the pinned read. Every other decided row is worded exactly as before.
    monkeypatch.setenv(D.ENV_SWITCH, "1")
    import datetime as _dt
    assert D.NOT_PUBLIC == {"crngo/mcp-cli", "tradingai-pro/trading-agent-skills", "samihalawa/brevo-mcp"}
    assert D.NOT_PUBLIC <= set(D.DECIDED) | set(D.DECIDED_TIERS)
    for repo in sorted(D.DECIDED):
        url = "https://github.com/" + repo
        for model in ("LOW", "MEDIUM", "HIGH"):
            g = T.trust_gate(url, "x", {"overall_risk": model})
            assert g["published_overall_risk"] == "CRITICAL"
        note = P.report_note({"report": g["report"], "model_tier": "HIGH", "tier": "CRITICAL"})
        day = _dt.date.fromisoformat(D.DECIDED[repo]["date"])
        line = (" The repository is no longer public. This rating rests on the code as we read it on "
                f"{day.day} {day:%B %Y}.")
        if repo in D.NOT_PUBLIC:
            assert note.endswith("from the listing alone." + line) and note.count("no longer public") == 1
            assert g["report"]["not_public"] is True
        else:
            assert "no longer public" not in note and "not_public" not in g["report"]
            assert note.endswith("from the listing alone.")
        assert not any(w in note.lower() for w in I.BANNED)


def test_a_page_for_a_repository_that_is_no_longer_public_has_no_link_to_the_file(monkeypatch):
    # The file no longer opens, so the page does not link it; the dispute link stays. A decided row
    # whose repository is still public keeps its link.
    monkeypatch.setenv(D.ENV_SWITCH, "1")
    from tests.test_public_pages import _view
    for repo in sorted(D.DECIDED):
        url = "https://github.com/" + repo
        g = T.trust_gate(url, "x", {"overall_risk": "HIGH"})
        h = P.render_page(_view(url=url, tier="CRITICAL", model_tier="HIGH", report=g["report"],
                                server_id=D.DECIDED[repo]["server_id"]))
        assert "Contest this or report a change" in h
        if repo in D.NOT_PUBLIC:
            assert "The repository is no longer public. This rating rests on the code as we read it on" in h
            assert "See the file" not in h and D.DECIDED[repo]["pinned"] not in h
        else:
            assert "See the file</a>." in h and D.DECIDED[repo]["pinned"] in h and "no longer public" not in h


NPM_URL = "https://www.npmjs.com/package/@acme/notes-mcp"
NPM_ROW = dict(locator="npm:@acme/notes-mcp", name="@acme/notes-mcp", server_id="9f7c24ec7a2f8d35a62bff467198de38",
               decision_id="RC-20261225-07aac46490", old_tier="MEDIUM", tier="HIGH", direction="raise",
               finding_class="install_changes_assistant_settings",
               finding="The npm postinstall script adds a server entry to the user's assistant settings file.",
               evidence=[{"url": f"{NPM_URL}/v/0.23.45?activeTab=code", "pinned": "0.23.45",
                          "marker": "writeFileSync(settingsPath, text);"}])


def test_an_npm_package_decision_is_published_under_its_package_key(monkeypatch):
    """Ten npm listings decided High on 2026-12-25 never reached the site: the importer took only
    GitHub links and the trust gate looked decisions up by repository only."""
    decided, tiers, _, skipped = I.build(table([table_row(**NPM_ROW)]))
    assert not skipped and not decided and tiers["npm:@acme/notes-mcp"]["pinned"] == "0.23.45"
    monkeypatch.setattr(D, "DECIDED_TIERS", tiers)
    monkeypatch.setattr(D, "enabled", lambda: True)
    monkeypatch.setattr(D, "tiers_enabled", lambda: True)
    gate = T.trust_gate(NPM_URL, "@acme/notes-mcp", {"overall_risk": "MEDIUM"})
    assert gate["published_overall_risk"] == "HIGH" and gate["report"]["kind"] == "decided_tier"
    assert T._decided_key(NPM_URL) == "npm:@acme/notes-mcp"
    # another package, the same name on PyPI, and a deeper npm link are not this decision
    for other in ("https://www.npmjs.com/package/@acme/notes", "https://pypi.org/project/notes-mcp/",
                  f"{NPM_URL}/v/0.23.45", "https://github.com/acme/notes-mcp"):
        assert T.trust_gate(other, "x", {"overall_risk": "MEDIUM"})["published_overall_risk"] == "MEDIUM"
    # decided against Medium only: a rescored listing is not moved
    assert T.trust_gate(NPM_URL, "x", {"overall_risk": "LOW"})["published_overall_risk"] == "LOW"
    monkeypatch.setattr(D, "tiers_enabled", lambda: False)
    assert T.trust_gate(NPM_URL, "x", {"overall_risk": "MEDIUM"})["published_overall_risk"] == "MEDIUM"


@pytest.mark.parametrize("ev", [
    {"url": "https://www.npmjs.com/package/@acme/other/v/0.23.45?activeTab=code", "pinned": "0.23.45"},   # another package
    {"url": f"{NPM_URL}/v/0.23.46?activeTab=code", "pinned": "0.23.45"},                                  # another release
    {"url": f"{NPM_URL}/v/0.23.45?activeTab=code", "pinned": "latest"},                                   # not a release
    {"url": "https://github.com/acme/notes-mcp/blob/" + COMMIT + "/postinstall.js", "pinned": COMMIT},    # not the package
])
def test_an_npm_decision_needs_a_link_to_exactly_the_release_that_was_read(ev):
    row = table_row(**{**NPM_ROW, "evidence": [{**ev, "marker": "writeFileSync(settingsPath, text);"}]})
    decided, tiers, _, skipped = I.build(table([row]))
    assert decided == {} and tiers == {} and len(skipped) == 1


def test_the_refresh_tool_does_not_flag_a_release_pinned_decision():
    spec = importlib.util.spec_from_file_location("own_review_refresh", ROOT / "tools/evidence/own_review_refresh.py")
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    _, tiers, _, _ = I.build(table([table_row(**NPM_ROW)]))

    def never(*a):
        raise AssertionError("an npm decision must not be fetched")
    rep = R.refresh(tiers, get=never, now="2026-12-31T00:00:00Z")
    assert rep["rows"][0]["state"] == "release_pinned" and not rep["flagged"] and R.exit_code(rep) == 0


def test_a_row_decided_while_unrated_needs_the_tier_underneath():
    r = lowered(old_tier="UNRATED", tier="HIGH", direction="raise")
    I.MODEL_TIERS.clear()
    assert I.entry_from(r)[0] is None and "Unrated" in I.entry_from(r)[1]
    I.MODEL_TIERS[r["server_id"]] = "MEDIUM"
    try:
        key, entry = I.entry_from(r)
        assert key == "someone/catalogue-reader" and (entry["old_tier"], entry["tier"]) == ("MEDIUM", "HIGH")
        I.MODEL_TIERS[r["server_id"]] = "HIGH"            # not a movement: refused
        assert I.entry_from(r)[0] is None
    finally:
        I.MODEL_TIERS.clear()


def test_a_decided_tier_whose_repository_is_no_longer_public_keeps_its_rating_and_says_so(monkeypatch):
    # Rating judge, 2027-01-01: samihalawa/brevo-mcp (decided High) answers not found. The rating stays
    # on the code as read; the page gains the same fixed line and loses the link to the file.
    monkeypatch.setenv(D.ENV_SWITCH, "1")
    monkeypatch.setenv(D.ENV_TIERS, "1")
    from tests.test_public_pages import _view
    gone = sorted(D.NOT_PUBLIC & set(D.DECIDED_TIERS))
    assert gone == ["samihalawa/brevo-mcp"]
    still = next(r for r in sorted(D.DECIDED_TIERS) if r not in D.NOT_PUBLIC)
    for repo in gone + [still]:
        e = D.DECIDED_TIERS[repo]
        url = "https://github.com/" + repo
        g = T.trust_gate(url, "x", {"overall_risk": e["old_tier"]})
        assert g["published_overall_risk"] == e["tier"] and g["report"]["kind"] == "decided_tier"
        note = P.report_note({"report": g["report"], "model_tier": e["old_tier"], "tier": e["tier"]})
        h = P.render_page(_view(url=url, tier=e["tier"], model_tier=e["old_tier"], report=g["report"],
                                server_id=e["server_id"]))
        if repo in D.NOT_PUBLIC:
            assert g["report"]["not_public"] is True
            assert note.endswith(" The repository is no longer public. This rating rests on the code as we "
                                 "read it on 1 January 2027.") and note.count("no longer public") == 1
            assert "See the file" not in h and e["pinned"] not in h and "no longer public" in h
        else:
            assert "not_public" not in g["report"] and "no longer public" not in note
            assert "See the file</a>." in h
        assert not any(w in note.lower() for w in I.BANNED)
