"""tools/evidence/publisher_standing_dry_run.py reports, per rule, only the listings whose public answer
changes, with the direction, and writes nothing to the database."""
import json
import pathlib
import sys
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "evidence"))
import publisher_standing_dry_run as D  # noqa: E402
import trust_gating_override as T  # noqa: E402

DESC = "Reads and writes project notes for a team, lists them by tag and exports them as text files."
# id -> (name, url, overall, maintainer)
LISTINGS = {
    "ns": ("io.github.madeup-owner/tool", "https://github.com/microsoft/made-up-repo", "CRITICAL", "UNKNOWN_AUTHOR"),
    "ns_est": ("io.github.madeup-owner/two", "https://github.com/microsoft/made-up-two", "HIGH", "ESTABLISHED"),
    "ns_org": ("io.github.stripe/three", "https://github.com/microsoft/made-up-three", "HIGH", "UNKNOWN_AUTHOR"),
    "host": ("bucket", "https://madeup.storage.googleapis.com/mcp", "CRITICAL", "UNKNOWN_AUTHOR"),
    "dots": ("tool", "https://github.com/microsoft/../madeup-owner/tool", "HIGH", "UNKNOWN_AUTHOR"),
    "part": ("x", "https://github.com/micr0soft-tools/x", "CRITICAL", "ESTABLISHED"),
    "part_low": ("y", "https://github.com/micr0soft-tools/y", "LOW", "UNKNOWN_AUTHOR"),
    "held": ("x402 pay", "https://madeup2.storage.googleapis.com/mcp", "CRITICAL", "UNKNOWN_AUTHOR"),
    "plain": ("own", "https://github.com/madeup-owner/own", "CRITICAL", "UNKNOWN_AUTHOR"),
    "vendor": ("io.github.microsoft/mcp", "https://github.com/microsoft/mcp", "CRITICAL", "UNKNOWN_AUTHOR"),
}
# Nothing shows that these are not the publisher's own. id -> (name, url, source, id that answers)
UNPROVEN = {
    "cloud": ("io.madeup/madeup-cloud", "https://github.com/qdrant/madeup-cloud-registration", "mcp_registry", "cloud"),
    "proj": ("com.madeupproject/MadeupProject", "https://github.com/getsentry/MadeupProject", "mcp_registry", "proj"),
    "proj_dir1": ("Madeup Project", "https://github.com/getsentry/MadeupProject", "glama", "proj"),
    "proj_dir2": ("MadeupProject", "https://github.com/getsentry/MadeupProject", "glama", "proj"),
    "proj_repo1": ("MadeupProject", "https://github.com/getsentry/MadeupProject", "github", "proj"),
    "proj_repo2": ("getsentry/MadeupProject", "https://github.com/getsentry/MadeupProject", "github", "proj"),
    "proj_npm": ("madeupproject", "https://www.npmjs.com/package/madeupproject", "npm", "proj"),
    "proj_dir3": ("MadeupProj", "https://github.com/getsentry/madeupproject", "pulsemcp", "proj"),
    "cat": ("ai.com.madeup/catalogue", "https://github.com/modelcontextprotocol/catalogue", "mcp_registry", "cat"),
    "cat_repo": ("modelcontextprotocol/catalogue", "https://github.com/modelcontextprotocol/catalogue", "github", "cat"),
    "cat_dir": ("Madeup Catalogue", "https://github.com/modelcontextprotocol/catalogue", "pulsemcp", "cat"),
    "store": ("Madeup Storage (official hosted)", "https://storage.googleapis.com/madeup/mcp", "curated_hosted", "store"),
    # a directory's copy of a registry-style name: only the registry itself verifies the account
    "copy": ("io.github.madeup-owner/tool", "https://github.com/microsoft/tool", "glama", "copy"),
}
SAYS = {"ns": "account 'madeup-owner' listed", "ns_alias": "belongs to the organisation 'microsoft'",
        "ns_est": "has no organisation standing", "ns_org": "has the standing of 'stripe', not of 'microsoft'", "host": "first label 'madeup' is a name chosen by a customer",
        "dots": "opens 'madeup-owner'", "part": "changed spelling of the brand 'microsoft'",
        "part_low": "'micr0soft' of 'micr0soft-tools'"}
EXPECTED = {
    "registry_namespace": {"ns": "raised", "ns_alias": "raised", "ns_est": "standing_changed",
                           "ns_org": "standing_changed"},
    "customer_named_hosts": {"host": "raised"},
    "dot_segments": {"dots": "raised"},
    "brand_in_name_part": {"part": "raised", "part_low": "flag_added"},
}


@pytest.fixture
def database(tmp_path, monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_MODEL_VERSION_ORDER", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    url = f"sqlite:///{tmp_path}/seed.db"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    db, n = sessionmaker(bind=engine)(), 0
    rows = {**LISTINGS, "ns_alias": ("tool on a directory", "https://dir.example.org/tool", None, None)}
    for sid, (name, link, overall, maint) in rows.items():
        db.add(McpServerRegistry(server_id=sid, name=name, url=link, description=DESC, registry_source="mcp_registry",
                                 risk_tier=overall, scan_count=1))
        for axis, label in (("overall_risk", overall), ("maintainer_trust", maint)):
            if label:
                n += 1
                db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, p_top=.8,
                                       model_version="v5", scored_at=datetime(2026, 12, 20)))
    for sid in ("ns", "ns_alias"):
        db.add(ServerIdentity(server_id=sid, base_key="ns", identity_key="ns", identity_class="merged",
                              canonical_server_id="ns", rule="test"))
    db.commit()
    db.close()
    engine.dispose()
    return url


@pytest.mark.parametrize("rule", list(EXPECTED))
def test_each_rule_reports_its_own_listings_and_directions(database, tmp_path, monkeypatch, capsys, rule):
    monkeypatch.setenv("DATABASE_URL", database)
    out = tmp_path / "out"
    code = D.main(["--rule", rule, "--out", str(out)])
    summary = json.loads((out / f"{rule}.summary.json").read_text())
    if rule not in D.available():
        assert code == 2 and summary["next_step"] == "not in this checkout" and "answers_changed" not in summary
        return
    rows = {r["server_id"]: r for r in map(json.loads, (out / f"{rule}.jsonl").read_text().splitlines())}
    assert code == 0 and set(rows) == set(EXPECTED[rule])
    for sid, way in EXPECTED[rule].items():
        assert way in rows[sid]["directions"], rows[sid]
        assert rows[sid]["states_the_answer"] and SAYS[sid] in rows[sid]["evidence"]
    assert summary["rows_without_evidence"] == 0
    assert summary["answers_changed"] == len(rows) and summary["listings_total"] == len(LISTINGS) + 1
    assert summary["next_step"] == "packet to the judge"
    assert "UNKNOWN_AUTHOR" not in capsys.readouterr().out


def test_a_verified_account_is_reported_under_its_own_name(database):
    db = D.read_only_session(database)
    rows = {r["server_id"]: r for r in D.run(db, ["registry_namespace"])["registry_namespace"][0]}
    db.close()
    was, now = rows["ns_org"]["answer_before"], rows["ns_org"]["answer_after"]
    assert (was["standing"], now["standing"]) == ("publisher (microsoft)", "publisher (stripe)")
    assert now["record"] == rows["ns_org"]["states_the_answer"] == "cap: publisher (stripe)"
    assert was["tier"] == now["tier"] == "MEDIUM"


def test_a_rule_that_moves_one_listing_reports_every_listing_of_its_server(database, monkeypatch):
    """A decision below Critical stands on an entry once no organisation's cap covers it, and is then the
    answer of the server's main listing too."""
    import decided_rating_changes as DRC
    from app import rating_view as RV
    entry = {"tier": "HIGH", "date": "2026-12-30", "finding": "x", "old_tier": "CRITICAL", "kind": "decided_tier",
             "decision_id": "d1", "source": "AssayMark", "url": "https://example.org/x"}
    monkeypatch.setattr(DRC, "tier_for", lambda key, shown: entry if key == "microsoft/made-up-repo" and shown == "CRITICAL" else None)
    monkeypatch.setattr(RV, "judge_decision", lambda url: "d1" if "made-up-repo" in (url or "") else None)
    engine = create_engine(database)
    db = sessionmaker(bind=engine)()
    db.execute(text("UPDATE server_identity SET canonical_server_id = 'part_low' WHERE server_id = 'ns'"))
    db.add(ServerIdentity(server_id="part_low", base_key="p", identity_key="p", identity_class="merged",
                          canonical_server_id="part_low", rule="test"))
    db.commit()
    db.close()
    engine.dispose()
    db = D.read_only_session(database)
    rows = {r["server_id"]: r for r in D.run(db, ["registry_namespace"])["registry_namespace"][0]}
    db.close()
    for sid in ("part_low", "ns"):
        assert rows[sid]["directions"][0] == "raised" and rows[sid]["states_the_answer"] == "decision d1"
        assert "account 'madeup-owner' listed" in rows[sid]["evidence"]


def test_all_runs_every_rule_on_its_own_and_then_together(database, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database)
    D.main(["--rule", "all", "--out", str(tmp_path / "out")])
    got = {json.loads(line)["server_id"] for line in (tmp_path / "out" / "all.jsonl").read_text().splitlines()}
    assert got == {sid for rule in D.available() for sid in EXPECTED[rule]}
    assert all((tmp_path / "out" / f"{r}.summary.json").exists() for r in D.RULES)


def test_a_register_the_rules_do_not_touch_reports_zero(database, tmp_path, monkeypatch):
    engine = create_engine(database)
    with engine.begin() as c:
        c.execute(text("DELETE FROM mcp_server_registry WHERE server_id NOT IN ('plain', 'vendor')"))
    engine.dispose()
    db = D.read_only_session(database)
    for rule, (rows, summary) in D.run(db, D.available()).items():
        assert rows == [] and summary["answers_changed"] == 0 and summary["next_step"] == "zero live changes", rule
    db.close()


@pytest.mark.parametrize("overall", ["HIGH", "MEDIUM"])
def test_no_row_where_nothing_shows_another_publisher(database, overall):
    engine = create_engine(database)
    db = sessionmaker(bind=engine)()
    for table in ("server_identity", "mcp_llm_axis_scores", "mcp_server_registry"):
        db.execute(text(f"DELETE FROM {table}"))
    for n, (sid, (name, url, source, main)) in enumerate(UNPROVEN.items()):
        db.add(McpServerRegistry(server_id=sid, name=name, url=url, description=DESC, registry_source=source,
                                 risk_tier=overall, scan_count=1))
        db.add(ServerIdentity(server_id=sid, base_key=main, identity_key=main, identity_class="merged",
                              canonical_server_id=main, rule="test"))
        db.add(McpLlmAxisScore(id=n + 1, server_id=sid, axis_name="overall_risk", label=overall, p_top=.8,
                               model_version="v5", scored_at=datetime(2026, 12, 20)))
    db.commit()
    db.close()
    engine.dispose()
    db = D.read_only_session(database)
    for sid, (_, _, _, main) in UNPROVEN.items():
        got = D.answer(db, main)
        assert got["tier"] == "MEDIUM" and got["standing"].startswith("publisher"), sid
    for rule, (rows, summary) in D.run(db, [*D.available(), "all"]).items():
        assert rows == [] and summary["listings_whose_standing_or_flag_moves"] == 0, rule
    db.close()


def test_the_session_refuses_writes(database):
    db = D.read_only_session(database)
    with pytest.raises(Exception, match="readonly|read-only|query_only"):
        db.execute(text("UPDATE mcp_server_registry SET risk_tier = 'LOW'"))
    db.close()


def test_rules_are_restored_after_a_run():
    before = {a: getattr(T, a, None) for a, _ in D.RULES.values()}
    with pytest.raises(RuntimeError):
        with D.in_force():
            raise RuntimeError
    assert before == {a: getattr(T, a, None) for a, _ in D.RULES.values()}


def test_a_withheld_listing_never_names_a_tier(database):
    db = D.read_only_session(database)
    assert D.answer(db, "held") == {"status": "withheld", "tier": None, "impersonation_flag": False}
    db.close()
