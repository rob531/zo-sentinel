"""Evidence overlay for access control + maintainer record (app/axis_evidence.py).

Adversarial cases: spoofed namespaces, mixed auth paths, committed model labels, SUSPICIOUS,
garbage metadata, and the invariant that the published tier cannot move."""
import json

import pytest

from app import axis_evidence as E
from app import public_pages as P


def _meta(*methods):
    return json.dumps({"remotes": [{"url": "https://x.example/mcp", "authentication_method": m}
                                   for m in methods]})


@pytest.mark.parametrize("method,label", [
    ("OAuth with CourtListener account", "MODERATE"),
    ("OAuth 2.1 (WorkOS AuthKit, DCR)", "STRONG"),
    ("oauth2 + PKCE", "STRONG"),
    ("OAuth bearer token", "MODERATE"),        # OAuth's own token is not a static secret
    ("api_key", "WEAK"),
    ("Bearer token", "WEAK"),
    ("Vinkius token embedded in URL path", "WEAK"),
    ("open", "WEAK"),
    ("none", "WEAK"),
    ("OAuth (PKCE) or API key", "WEAK"),       # weakest advertised path wins
])
def test_auth_mapping(method, label):
    assert E.auth_from_metadata(_meta(method))[0] == label


def test_weakest_across_remotes():
    assert E.auth_from_metadata(_meta("OAuth 2.1", "api key"))[0] == "WEAK"


@pytest.mark.parametrize("raw", [None, "", "not json", "[]", json.dumps({"remotes": "x"}),
                                 json.dumps({"remotes": [1, None, {"authentication_method": 5}]}),
                                 _meta("Sign-in"), _meta("openid-connect")])
def test_no_evidence_no_label(raw):
    assert E.auth_from_metadata(raw) is None


@pytest.mark.parametrize("src,name,ok", [
    ("mcp_registry", "ch.opencaselaw/swiss-caselaw", True),
    ("mcp_registry", "io.modelcontextprotocol/everything", True),
    ("mcp_registry", "io.github.alice/weather", False),     # GitHub login only, not a domain
    ("mcp_registry", "com.github.alice/weather", False),
    ("mcp_registry", "weather-server", False),
    ("mcp_registry", "ch.opencaselaw/a/b", False),
    ("mcp_registry", "-bad.example/x", False),
    ("glama", "ch.opencaselaw/swiss-caselaw", False),       # namespace-shaped name from elsewhere
    ("github", "com.microsoft/spoof", False),
    ("curated_hosted", "com.midpage/x", False),
])
def test_registry_namespace(src, name, ok):
    assert (E.maintainer_from_registry(src, name) is not None) is ok


def test_domain_reversed_in_evidence():
    assert "opencaselaw.ch" in E.maintainer_from_registry("mcp_registry", "ch.opencaselaw/x")[1]


def test_fill_in_only():
    axes = {"auth_strength": "WEAK", "maintainer_trust": "COMMUNITY", "overall_risk": "HIGH"}
    out, ev = E.overlay(axes, "mcp_registry", "com.acme/x", _meta("OAuth 2.1"))
    assert out == axes and ev == {}


def test_suspicious_never_upgraded():
    out, ev = E.overlay({"maintainer_trust": "SUSPICIOUS"}, "mcp_registry", "com.acme/x", None)
    assert out["maintainer_trust"] == "SUSPICIOUS" and not ev


def test_unknowns_filled_with_evidence_and_input_untouched():
    axes = {"auth_strength": "UNKNOWN", "maintainer_trust": "UNKNOWN_AUTHOR", "overall_risk": "MEDIUM"}
    out, ev = E.overlay(axes, "mcp_registry", "com.acme/x", _meta("OAuth"))
    assert out["auth_strength"] == "MODERATE" and out["maintainer_trust"] == "VERIFIED"
    assert out["overall_risk"] == "MEDIUM" and set(ev) == {"auth_strength", "maintainer_trust"}
    assert axes["auth_strength"] == "UNKNOWN"


def test_switch_default_off(monkeypatch):
    monkeypatch.delenv(E.ENV_SWITCH, raising=False)
    assert not E.enabled()
    monkeypatch.setenv(E.ENV_SWITCH, "1")
    assert E.enabled()


def test_page_shows_evidence_and_keeps_tier():
    v = {"server_id": "abc", "name": "com.acme/x", "url": "https://acme.com", "source": "mcp_registry",
         "description": "d", "status": "scored", "tier": "MEDIUM", "evidence": 0.7,
         "axes": {"overall_risk": "MEDIUM", "auth_strength": "MODERATE", "maintainer_trust": "VERIFIED"},
         "axis_evidence": {"maintainer_trust": "Publisher proved control of acme.com <b>"},
         "scored_at": None, "model_version": "v5", "trusted_cap": False, "held_back": False}
    h = P.render_page(v)
    assert "domain verified" in h and "Verified publisher" not in h
    assert "acme.com &lt;b&gt;" in h and "MEDIUM" in h
    # a model-committed VERIFIED (no overlay evidence) keeps the generic phrase
    assert "Verified publisher" in P.render_page({**v, "axis_evidence": {}})


def test_overlay_runs_after_tier_is_fixed():
    """The tier must come from the model's labels, never the overlaid ones (trust_gate reads
    maintainer_trust, so feeding it VERIFIED could cap a HIGH to MEDIUM)."""
    import inspect
    src = inspect.getsource(P.load_public_view)
    assert src.index("published_tier(") < src.index("_axis_evidence.overlay(")


def test_mcp_payload_names_sources():
    from datetime import datetime, timezone
    from app import mcp_endpoint as M
    v = {"server_id": "abc", "name": "n", "url": "https://a.example", "source": "pulsemcp",
         "description": "d", "status": "scored", "tier": "LOW", "evidence": 0.5,
         "axes": {"overall_risk": "LOW", "auth_strength": "WEAK"},
         "axis_evidence": {"auth_strength": "From the listing's stated sign-in method: open"},
         "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": False,
         "held_back": False}
    p = M.assessment_payload(v)
    assert p["tier"] == "LOW" and p["axis_sources"] == {"Access control": v["axis_evidence"]["auth_strength"]}
    assert "axis_sources" not in M.assessment_payload({**v, "axis_evidence": {}})
