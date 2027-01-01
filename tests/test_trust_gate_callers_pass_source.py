"""Every product caller of the trust gate passes the listing's registry_source, directly or through the shared
helpers (served_tier, app.rating_view), so all surfaces give one answer about whose standing a listing has."""
import ast
import pathlib
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import decided_rating_changes as DRC
import served_tier as S
from app import public_pages as PP
from app import rating_view as RV
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

ROOT = pathlib.Path(__file__).resolve().parents[1]
# function -> how many positional arguments it takes to have given the source
SOURCE_AT = {"trust_gate": 4, "gate": 5, "published_tier": 6, "registry_target": 7}
GATE_OWNERS = ("_served", "served_tier", "ST", "S")


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            yield name, getattr(getattr(f, "value", None), "id", ""), node


def _leaves_the_source_out(name, node) -> bool:
    if any(k.arg == "source" for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args):
        return False
    if name == "published_tier" and len(node.args) >= 4:      # it was given a gate result, already decided
        return False
    return len(node.args) < SOURCE_AT[name]


def test_every_caller_passes_the_source():
    files = [*ROOT.glob("*.py"), *ROOT.glob("app/**/*.py"), *ROOT.glob("services/active/**/*.py"),
             *ROOT.glob("tools/rescore/*.py")]
    missing, seen = [], set()
    for p in files:
        text = p.read_text(encoding="utf-8")
        if p.name == "trust_gating_override.py" or not ("trust_gating_override" in text or "served_tier" in text):
            continue
        for name, owner, node in _calls(ast.parse(text)):
            if name not in SOURCE_AT or len(node.args) < 3 or (name == "gate" and owner not in GATE_OWNERS
                                                               and p.name != "served_tier.py"):
                continue
            if isinstance(node.args[0], ast.Constant) and node.args[0].value is None and name != "registry_target":
                continue                                       # no link, so no organisation can match
            seen.add(p.name)
            if _leaves_the_source_out(name, node):
                missing.append(f"{p.relative_to(ROOT)}:{node.lineno} {name}")
    assert missing == []
    assert {"served_tier.py", "rating_view.py", "public_pages.py", "verdict_breakdown_api.py",
            "scoring_consistency_audit_api.py", "apply_risk_tier_backfill.py"} <= seen and len(seen) > 25


@pytest.fixture
def db(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_MODEL_VERSION_ORDER", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _add(db, sid, name, url, source, overall="CRITICAL", main=None):
    db.add(McpServerRegistry(server_id=sid, name=name, url=url, registry_source=source, risk_tier=overall,
                             description="Reads and writes project notes for a team and exports them.", scan_count=1))
    n = db.query(McpLlmAxisScore).count()
    db.add(McpLlmAxisScore(id=n + 1, server_id=sid, axis_name="overall_risk", label=overall, p_top=.8,
                           model_version="v5", scored_at=datetime(2026, 12, 20)))
    if main:
        db.add(ServerIdentity(server_id=sid, base_key=main, identity_key=main, identity_class="merged",
                              canonical_server_id=main, rule="test"))
    db.commit()


@pytest.mark.parametrize("name,source,tier,org", [
    ("io.github.madeup-owner/tool", "mcp_registry", "CRITICAL", None),     # the registry shows another account
    ("io.github.madeup-owner/tool", "glama", "MEDIUM", "microsoft"),       # nothing shows that
    ("io.github.stripe/tool", "mcp_registry", "MEDIUM", "stripe"),         # a verified account: its own standing
])
def test_the_shared_helpers_and_the_page_give_the_gates_answer(db, name, source, tier, org):
    _add(db, "s1", name, "https://github.com/microsoft/tool", source)
    reg = db.get(McpServerRegistry, "s1")
    for g in (RV.gate_for(db, reg, {"overall_risk": "CRITICAL"}), RV.published_overall(db, reg)["gate"]):
        assert (g["published_overall_risk"], g["standing_org"]) == (tier, org)
    assert RV.published_overall(db, reg)["tier"] == tier
    view = PP.load_public_view(db, "s1")
    assert (view["tier"], view["cap_org"]) == (tier, org)
    assert S.registry_target("v5", {"overall_risk": "CRITICAL"}, reg.url, reg.name, "", source=source) == tier


def test_a_record_on_another_listing_is_read_with_that_listings_source(db, monkeypatch):
    """A decision below Critical stays under the cap of a listing that has a verified organisation's standing,
    and stands on an entry another account listed: then it is the server's answer."""
    entry = {"tier": "HIGH", "date": "2026-12-30", "finding": "x", "old_tier": "CRITICAL", "kind": "decided_tier",
             "decision_id": "d1", "server_id": "s2", "source": "AssayMark", "url": "https://example.org/x"}
    monkeypatch.setattr(DRC, "tier_for", lambda key, shown: entry if key == "microsoft/tool" and shown == "CRITICAL" else None)
    monkeypatch.setattr(RV, "judge_decision", lambda url: "d1" if url and "microsoft/tool" in url else None)
    _add(db, "s1", "notes", "https://example.org/notes", "pulsemcp", "LOW", main="s1")
    _add(db, "s2", "io.github.madeup-owner/tool", "https://github.com/microsoft/tool", "mcp_registry", main="s1")
    others = RV.other_records(db, ["s1"])["s1"]
    assert [o[3] for o in others] == ["mcp_registry"]
    gate = RV.gate_for(db, db.get(McpServerRegistry, "s1"), {"overall_risk": "LOW"})
    assert gate["published_overall_risk"] == "HIGH" and gate["standing_org"] is None
    unlisted = [(u, n, labels, "glama") for u, n, labels, _ in others]
    assert S.gate("https://example.org/notes", "notes", {"overall_risk": "LOW"}, unlisted)["published_overall_risk"] == "LOW"
    record = RV.record_gates(db, ["s2"])["s2"]
    assert record["published_overall_risk"] == "HIGH" and record["standing_org"] is None
