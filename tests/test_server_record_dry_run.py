"""The dry run lists exactly the listings whose shown rating changes, each with the record that states it."""
import json
import os
import sys
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools", "evidence"))
import decided_rating_changes as D  # noqa: E402
import server_record_dry_run as X  # noqa: E402
import trust_gating_override as T  # noqa: E402
import version_floors as F  # noqa: E402
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity  # noqa: E402

GH, NPM = "https://github.com/", "https://www.npmjs.com/package/"
PKG = next(k[1] for k in F.FLOORS if k[0] == "npm" and not k[1].startswith("@"))
RAISED = next(k for k, e in D.DECIDED_TIERS.items() if e["old_tier"] == "MEDIUM" and e["tier"] == "HIGH")
REPORTED = sorted(T._ISLAND_REPOS)[0]
LISTINGS = [  # id, url, model tier, main listing, description
    ("floor-main", GH + "madeup-owner/x", "MEDIUM", None, "Keeps notes."),
    ("floor-pkg", NPM + PKG, "MEDIUM", "floor-main", "Keeps notes."),
    ("dec-main", NPM + "made-up-notes", "LOW", None, "Keeps notes."),
    ("dec-gh", GH + RAISED, "MEDIUM", "dec-main", "Keeps notes."),
    ("sub", GH + REPORTED + "/tree/main/server", "MEDIUM", None, "Keeps notes."),
    ("held", GH + REPORTED, "MEDIUM", None, "An agentic commerce helper."),
    ("held-plain", GH + "madeup-owner/shop", "HIGH", None, "An agentic commerce helper."),
    ("already", GH + REPORTED, "MEDIUM", None, "Keeps notes."),
    ("unscored", GH + REPORTED, None, None, "Keeps notes."),
    ("held-unscored", GH + REPORTED, None, None, "An agentic commerce helper."),
    ("cap-main", GH + "microsoft/made-up", "HIGH", None, "Keeps notes."),
    ("cap-gh", GH + RAISED, "MEDIUM", "cap-main", "Keeps notes."),
    ("plain", GH + "madeup-owner/notes", "MEDIUM", None, "Keeps notes."),
    ("facts-main", GH + "browserbase/mcp-server-browserbase", "MEDIUM", None, "Keeps notes."),
    ("facts-pkg", NPM + "@browserbasehq/mcp", "MEDIUM", "facts-main", "Keeps notes."),
]


@pytest.fixture()
def url(tmp_path, monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_MODEL_VERSION_ORDER", "IDENTITY_RESOLVE", *X.SWITCHES):
        monkeypatch.setenv(k, "1")          # so that every value the tool sets is put back afterwards
        monkeypatch.delenv(k)
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5")
    url = f"sqlite:///{tmp_path}/register.db"
    monkeypatch.setenv("DATABASE_URL", url)
    eng = create_engine(url)
    Base.metadata.create_all(eng)
    s, n = sessionmaker(bind=eng)(), 0
    for sid, link, tier, main, desc in LISTINGS:
        s.add(McpServerRegistry(server_id=sid, name=sid, url=link, description=desc, registry_source="github",
                                risk_tier=tier or "unassessed"))
        for axis, label in (("overall_risk", tier), ("maintainer_trust", "UNKNOWN_AUTHOR"), ("auth_strength", "WEAK"),
                            ("capability_breadth", "BROAD"), ("data_sensitivity", "INTERNAL"),
                            ("network_egress", "EXTERNAL"), ("exploit_surface", "MODERATE")) if tier else ():
            n += 1
            s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, p_top=.8, model_version="v5",
                                  scored_at=datetime(2026, 12, 20)))
        if main:
            s.add(ServerIdentity(server_id=sid, base_key=main, identity_key=main, identity_class="merged",
                                 canonical_server_id=main, rule="t"))
    s.commit()
    s.close()
    eng.dispose()
    return url


def _run(tmp_path):
    code = X.main(["--out", str(tmp_path / "out")])
    read = lambda n: [json.loads(x) for x in (tmp_path / "out" / n).read_text().splitlines()]  # noqa: E731
    return code, read("rating_changes.jsonl"), read("package_facts.jsonl"), \
        json.loads((tmp_path / "out" / "summary.json").read_text())


def test_every_changed_listing_moves_to_the_tier_its_record_states(url, tmp_path):
    code, rows, facts, summary = _run(tmp_path)
    got = {r["server_id"]: (r["answer_before"], r["answer_after"], r["rule"]) for r in rows}
    assert got == {
        "floor-main": ("MEDIUM", "CRITICAL", "version_floor/other_listing"),
        "floor-pkg": ("MEDIUM", "CRITICAL", "version_floor/other_listing"),
        "dec-main": ("LOW", "HIGH", "judge_decision/other_listing"),
        "dec-gh": ("LOW", "HIGH", "judge_decision/other_listing"),
        "sub": ("MEDIUM", "CRITICAL", "public_report/sub_folder"),
        "held": (X.WITHHELD, "CRITICAL", "public_report/through_the_hold"),
        "held-unscored": (X.WITHHELD, "CRITICAL", "public_report/no_model_score"),
        "unscored": ("unassessed", "CRITICAL", "public_report/no_model_score"),
    }
    assert code == 0 and summary["flagged"] == [] and all(r["record"]["tier"] == r["answer_after"] for r in rows)
    assert next(r for r in rows if r["server_id"] == "dec-main")["record"]["id"] == D.DECIDED_TIERS[RAISED]["decision_id"]
    assert summary["listings_read"] == len(LISTINGS) and summary["rating_changes"] == 8
    assert summary["per_rule"]["version_floor/other_listing"] == 2
    assert {f["server_id"] for f in facts} == {"facts-main", "facts-pkg"} and summary["package_facts_only"] == 2
    notes = [json.loads(x) for x in (tmp_path / "out" / "capped_decisions.jsonl").read_text().splitlines()]
    assert {n["server_id"]: n["answer"] for n in notes} == {"cap-main": "MEDIUM", "cap-gh": "MEDIUM"}
    assert summary["capped_decision_notes"] == 2 and "would be High" in notes[0]["note"]


def test_a_decision_that_lifted_a_verified_cap_would_be_flagged(url, tmp_path, monkeypatch):
    from app import public_pages as P
    real = P.load_public_view
    record = {**D.DECIDED_TIERS[RAISED], "kind": "decided_tier", "source": D.SOURCE, "listing_url": GH + RAISED}
    monkeypatch.setattr(P, "load_public_view", lambda db, sid: (
        {**real(db, sid), "tier": "HIGH", "report": record, "capped_decision": None}
        if sid == "cap-main" else real(db, sid)))
    code, _, _, summary = _run(tmp_path)
    assert code == 2 and set(summary["flagged"]) == {"cap-main", "cap-gh"}


def test_a_row_that_does_not_reach_its_recorded_tier_is_flagged(url, tmp_path, monkeypatch):
    from app import public_pages as P
    real = P.load_public_view
    monkeypatch.setattr(P, "load_public_view", lambda db, sid: (
        {**real(db, sid), "tier": "HIGH"} if sid == "sub" else real(db, sid)))
    code, rows, _, summary = _run(tmp_path)
    assert code == 2 and summary["flagged"] == ["sub"]
    assert len(next(r for r in rows if r["server_id"] == "sub")["flags"]) == 2


def test_the_session_cannot_write(url):
    from sqlalchemy import text
    db = X.open_session(url)
    with pytest.raises(OperationalError):
        db.execute(text("UPDATE mcp_server_registry SET risk_tier = 'LOW'"))
    db.close()
