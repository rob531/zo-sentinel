"""The drift guard counts a decided rating the site has not deployed yet on its own, never as drift."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools" / "rescore")]
import registry_tier_drift_guard as G  # noqa: E402

URL = "https://github.com/Acme/Tool"
W = {"acme/tool": ("HIGH", "MEDIUM"), "acme/bad": ("CRITICAL", None)}


def live(reg, planner, served, url=URL, waiting=W):
    return G.compare_live({"s": served}, {}, {"s": reg}, {"s": planner}, {"s": url}, waiting)


def counts(r):
    return r["mismatch"], r["planner_vs_live_mismatch"], r["decided_waiting_for_deploy"]


def test_checkout_ahead_or_level_with_the_site():
    assert counts(live("HIGH", "HIGH", "MEDIUM")) == (0, 0, 1)      # checkout already has the decision
    assert counts(live("HIGH", "MEDIUM", "MEDIUM")) == (0, 0, 1)    # checkout on the served commit
    assert counts(live("CRITICAL", "LOW", "LOW", "https://github.com/acme/bad")) == (0, 0, 1)


@pytest.mark.parametrize("args", [
    ("CRITICAL", "HIGH", "MEDIUM"),                                 # register is not the decided tier
    ("HIGH", "HIGH", "LOW"),                                        # site is not on the tier it replaces
    ("MEDIUM", "MEDIUM", "HIGH"),                                   # the wrong way round
    ("HIGH", "HIGH", "MEDIUM", "https://github.com/acme/other"),    # no decision for this repository
    ("HIGH", "HIGH", "MEDIUM", None),
    ("HIGH", "HIGH", "MEDIUM", URL, {}),                            # no basis: nothing is excused
])
def test_everything_else_is_still_drift(args):
    assert live(*args)["mismatch"] == 1


def test_waiting_is_main_minus_served():
    main = {"a/a": ("R1", "HIGH", "MEDIUM"), "a/b": ("R2", "HIGH", "MEDIUM"), "a/c": ("R4", "LOW", "MEDIUM")}
    assert G.waiting_decisions(main, {"a/a": ("R1", "HIGH", "MEDIUM"), "a/c": ("R3", "HIGH", "MEDIUM")}) == {
        "a/b": ("HIGH", "MEDIUM"), "a/c": ("LOW", "MEDIUM")}


def test_reads_the_real_table_and_refuses_a_missing_one():
    import decided_rating_changes as D
    got = G.read_decided((ROOT / G.DECIDED_FILE).read_text(encoding="utf-8"))
    assert set(got) == set(D.DECIDED) | set(D.DECIDED_TIERS)
    with pytest.raises(ValueError):
        G.read_decided("DECIDED: dict = {}")


def test_no_basis_when_the_site_cannot_be_read(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(G.urllib.request, "urlopen", boom)
    w, basis = G.load_waiting("https://example.invalid")
    assert w == {} and "error" in basis
