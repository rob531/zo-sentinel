"""GET /scoring/axis-criteria must describe the scoring that is served, not a separate story."""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "rescore"))

DISCLAIMER = (
    "Risk labels are automated heuristic estimations, not statements of fact, official evaluations "
    "or security advice. A lower label does not mean a server is free of vulnerabilities, and a "
    "higher label does not mean it is malicious.")


@pytest.fixture(scope="module")
def body():
    from fastapi.testclient import TestClient

    from app.main import app
    r = TestClient(app).get("/scoring/axis-criteria")
    assert r.status_code == 200, r.text
    return r.json()


def test_axes_and_labels_match_the_scorer(body):
    from score_validity import AXIS_LABELS, CANONICAL_AXIS_ORDER
    assert [a["name"] for a in body["axes"]] == list(CANONICAL_AXIS_ORDER)
    assert {a["name"]: tuple(a["possible_labels"]) for a in body["axes"]} == AXIS_LABELS


def test_axis_wording_matches_the_server_pages(body):
    from app.public_pages import AXIS_HELP, AXIS_TITLES
    for a in body["axes"]:
        assert (a["label"], a["description"]) == (AXIS_TITLES[a["name"]], AXIS_HELP[a["name"]])


def test_tiers_are_the_served_tiers(body):
    from served_tier import TIERS
    assert tuple(t["tier"] for t in body["risk_tiers"]) == TIERS
    assert "risk_tier_thresholds" not in body   # no numeric cut-offs exist in the served scoring


@pytest.mark.parametrize("url,name,labels,tier", [
    ("https://example.test/a", "a", {"overall_risk": "HIGH"}, "HIGH"),
    ("https://github.com/stripe/agent-toolkit", "Stripe", {"overall_risk": "CRITICAL"}, "MEDIUM"),
    ("https://github.com/stripe/agent-toolkit", "Stripe", {"overall_risk": "LOW"}, "LOW"),
    ("https://example.test/a", "a", {"overall_risk": "HIGH", "maintainer_trust": "ESTABLISHED"}, "MEDIUM"),
    ("https://example.test/a", "a", {"overall_risk": "HIGH", "maintainer_trust": "VERIFIED"}, "MEDIUM"),
    ("https://example.test/a", "a", {"overall_risk": "HIGH", "maintainer_trust": "COMMUNITY"}, "HIGH"),
    ("https://github.com/g00gle/mcp", "g00gle", {"overall_risk": "HIGH", "maintainer_trust": "VERIFIED"}, "HIGH"),
])
def test_tier_rule_describes_what_the_serving_code_does(body, url, name, labels, tier):
    from served_tier import published_tier
    assert "capped at MEDIUM" in body["tier_rule"]
    assert published_tier(url, name, labels) == tier


def test_disclaimer_is_word_for_word(body):
    assert body["disclaimer"] == DISCLAIMER


def test_says_what_ratings_rest_on(body):
    assert "public listing" in body["basis"] and "not read its code" in body["basis"]
    assert "Six of the seven" in body["axes_note"]
