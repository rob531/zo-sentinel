"""A listing change never lowers a published tier by itself: the rule, and the three facts that make it hold today."""
import re
from pathlib import Path

import pytest

import tier_hold as TH
from tools.canonical import identity_rules as IR

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = "a" * 64, "b" * 64


def test_off_by_default(monkeypatch):
    monkeypatch.delenv(TH.ENV_SWITCH, raising=False)
    assert TH.decide("HIGH", OLD, "LOW", NEW) == TH.Decision("LOW", False, "LOW")


@pytest.mark.parametrize("pub,new,want,held", [
    ("HIGH", "MEDIUM", "HIGH", True),
    ("CRITICAL", "LOW", "CRITICAL", True),
    ("MEDIUM", "HIGH", "HIGH", False),          # a rise applies at once
    ("HIGH", "HIGH", "HIGH", False),
    ("unassessed", "LOW", "LOW", False),        # nothing published yet
    ("HIGH", "UNRATED", "UNRATED", False),      # not a tier: other rules decide
    (None, "MEDIUM", "MEDIUM", False),
])
def test_changed_listing(pub, new, want, held):
    d = TH.decide(pub, OLD, new, NEW, on=True)
    assert (d.tier, d.held, d.read_tier) == (want, held, new)


def test_same_text_is_not_held():
    assert TH.decide("HIGH", OLD, "MEDIUM", OLD, on=True).held is False


def test_unknown_earlier_fingerprint_is_held():
    assert TH.decide("HIGH", None, "MEDIUM", NEW, on=True) == TH.Decision("HIGH", True, "MEDIUM")


@pytest.mark.parametrize("backing", TH.BACKING)
def test_backing_releases(backing):
    assert TH.decide("HIGH", OLD, "MEDIUM", NEW, backed_by=backing, on=True).tier == "MEDIUM"


def test_publisher_statement_is_not_backing():
    assert TH.decide("HIGH", OLD, "MEDIUM", NEW, backed_by="publisher_statement", on=True).held


def test_env_switch(monkeypatch):
    monkeypatch.setenv(TH.ENV_SWITCH, "1")
    assert TH.decide("HIGH", OLD, "LOW", NEW).held
    assert "HIGH stays" in TH.held_line(TH.decide("HIGH", OLD, "LOW", NEW))


# --- the three facts that make the rule hold today, with nothing switched on ---------------------
def test_importer_never_overwrites_a_listing():
    src = (ROOT / "harvest" / "sprint_import.py").read_text(encoding="utf-8")
    inserts = re.findall(r"INSERT INTO mcp_server_registry.*?ON CONFLICT \(server_id\) DO (\w+)", src, re.S)
    assert inserts and set(inserts) == {"NOTHING"}
    # One exception: a name now held by another repository (by GitHub's id) starts over, without a rating.
    updates = re.findall(r"UPDATE\s+mcp_server_registry\s+SET.*?WHERE[^\n]*", src, re.S | re.I)
    assert len(updates) == 1
    assert "risk_tier = 'unassessed' WHERE server_id = %s AND gh_repo_id = %s" in updates[0]


def test_changed_listing_goes_to_history_not_the_registry():
    src = (ROOT / "harvest" / "sprint_import.py").read_text(encoding="utf-8")
    assert "mcp_listing_history" in src and "ON CONFLICT (server_id, listing_sha256) DO NOTHING" in src


def test_canonical_pick_ignores_tier():
    code = IR._pick_canonical.__code__
    names = set(code.co_names) | {n for c in code.co_consts if hasattr(c, "co_names") for n in c.co_names}
    assert not names & {"tier", "risk_tier", "overall_risk"}
    assert "scored" in names        # only whether a listing has a published tier at all
