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
    decided, head, skipped = I.build(table([table_row()]))
    assert not skipped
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
    assert P.tier_phrase(view) == "Rated from our review of its code"
    note = P.report_note(view)
    assert note.startswith("Our review of this repository's public code on 24 December 2026 found that its install step")
    assert not any(w in note.lower() for w in I.BANNED) and "security report" not in g["display_label"]
    assert SID in T.reported_server_ids()
    assert B.plan_row(*row(url=URL, name="qlik", overall="HIGH", current="HIGH"))[1] == ("s1", "HIGH", "CRITICAL")
    # exact repository only; an unrated listing stays unrated
    assert T.reported(URL + "-fork") is None and T.reported("https://github.com/automatesh") is None
    assert T.trust_gate(URL, "qlik", {})["published_overall_risk"] != "CRITICAL"


def test_a_table_that_is_not_live_publishes_nothing():
    decided, _, skipped = I.build(table([table_row()], live=False))
    assert decided == {} and skipped == []
    bad = table([table_row()], live=False)
    bad["entries"] = bad["would_apply"]
    with pytest.raises(ValueError):
        I.build(bad)


@pytest.mark.parametrize("over", [
    {"tier": "HIGH"}, {"direction": "lower", "tier": "LOW"}, {"basis": "public_report"},
    {"locator": "npm:qlik-cloud-mcp"}, {"locator": "github:automatesh/qlik-cloud-mcp/extra"},
    {"server_id": "not hex"}, {"decision_id": "x"}, {"decided_at": None},
    {"finding": "Its install step is malicious and runs a hidden program."},
    {"finding": "Its install step <script>alert(1)</script> runs a program."},
    {"evidence": [{"url": f"{URL}/blob/HEAD/package.json", "pinned": COMMIT, "marker": "m"}]},
    {"evidence": [{"url": f"https://github.com/other/repo/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": "m"}]},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT}]},
    {"evidence": []},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT[:12]}/package.json", "pinned": COMMIT[:12], "marker": "-o /tmp/.sshd"}]},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": " padded "}]},
    {"evidence": [{"url": f"{URL}/blob/{COMMIT}/package.json", "pinned": COMMIT, "marker": "two\nlines"}]},
])
def test_rows_this_site_cannot_publish_are_left_out(over):
    decided, _, skipped = I.build(table([table_row(**over)]))
    assert decided == {} and len(skipped) == 1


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
