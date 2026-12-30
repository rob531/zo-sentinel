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
    ("mcp_registry", "ai.smithery/some-server", False),          # aggregator's own domain
    ("mcp_registry", "live.alpic.foo/x", False),
    ("mcp_registry", "dev.workers.alice/x", False),              # x.workers.dev subdomain
    ("mcp_registry", "com.pulsemcp/x", False),
    ("mcp_registry", "ai.smitheryfake/x", True),                 # prefix match is label-exact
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
    out, ev = E.overlay(axes, "mcp_registry", "com.acme/x", _meta("OAuth 2.1"), ("oauth", True, None))
    assert out == axes and ev == {}


def test_suspicious_never_upgraded():
    out, ev = E.overlay({"maintainer_trust": "SUSPICIOUS"}, "mcp_registry", "com.acme/x", None)
    assert out["maintainer_trust"] == "SUSPICIOUS" and not ev


def test_unknowns_filled_with_evidence_and_input_untouched():
    axes = {"auth_strength": "UNKNOWN", "maintainer_trust": "UNKNOWN_AUTHOR", "overall_risk": "MEDIUM"}
    out, ev = E.overlay(axes, "mcp_registry", "com.acme/x", _meta("OAuth"), ("oauth", False, None))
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


# ---------------------------------------------------------------- observed sign-in (prereg 12-17)
from datetime import datetime, timedelta, timezone  # noqa: E402

OPEN = {"sid": "a", "url": "https://h.example/mcp", "init_status": 200, "init_ok": True, "prm": None, "asm": None}
OAUTH_PKCE = {"sid": "b", "url": "https://h.example/mcp", "init_status": 401, "init_ok": False,
              "prm": {"resource": "x"}, "asm": {"code_challenge_methods_supported": ["S256"]}}
OAUTH_PLAIN = {**OAUTH_PKCE, "asm": {"code_challenge_methods_supported": ["plain"]}}
OAUTH_PRM_ONLY = {**OAUTH_PKCE, "asm": None}
STATIC = {"sid": "c", "url": "https://h.example/mcp", "init_status": 401, "init_ok": False, "prm": None, "asm": None}


@pytest.mark.parametrize("rec,want", [
    (OPEN, ("open", False)), (OAUTH_PKCE, ("oauth", True)), (OAUTH_PLAIN, ("oauth", False)),
    (OAUTH_PRM_ONLY, ("oauth", False)), (STATIC, ("static", False)),
    ({**STATIC, "init_status": 403}, ("static", False)),
    ({**STATIC, "init_status": 404}, ("unclear", False)),
    ({**STATIC, "init_status": 402}, ("unclear", False)),             # payment wall is not auth
    ({**STATIC, "init_status": "ERR:SSLError"}, ("unclear", False)),
    ({**OPEN, "init_ok": False, "init_status": 200}, ("unclear", False)),  # 200 but not JSON-RPC
    ({**OAUTH_PKCE, "asm": {"code_challenge_methods_supported": None}}, ("oauth", False)),
    ({**OAUTH_PKCE, "asm": {"code_challenge_methods_supported": ["S256", "plain"]}}, ("oauth", False)),
    ({**OAUTH_PKCE, "asm": {"code_challenge_methods_supported": ["plain", "S256"]}}, ("oauth", False)),
])
def test_classify_probe(rec, want):
    assert E.classify_probe(rec) == want


@pytest.mark.parametrize("rec,want", [
    # a block page is not the server asking for a credential
    ({**STATIC, "init_status": 403, "blocked": True}, ("unclear", False)),
    ({**STATIC, "init_status": 403, "www_authenticate": None}, ("unclear", False)),
    ({**STATIC, "init_status": 403, "www_authenticate": "Bearer"}, ("static", False)),
    ({**STATIC, "init_status": 401, "www_authenticate": None}, ("static", False)),      # 401 is the server's own
    ({**OAUTH_PKCE, "init_status": 403, "blocked": True}, ("oauth", True)),            # published metadata still counts
    ({**OPEN, "blocked": True}, ("unclear", False)),
    # answering initialize is not being open: the tool list decides when it was asked
    ({**OPEN, "tools_ok": True, "tools_status": 200}, ("open", False)),
    ({**OPEN, "tools_ok": False, "tools_status": 401}, ("static", False)),
    ({**OPEN, "tools_ok": False, "tools_status": 401, "asm": {"code_challenge_methods_supported": ["S256"]}}, ("oauth", True)),
    ({**OPEN, "tools_ok": False, "tools_status": 403, "www_authenticate": None}, ("unclear", False)),
    ({**OPEN, "tools_ok": False, "tools_status": 500}, ("unclear", False)),
    ({**OPEN, "tools_ok": False, "tools_status": None}, ("unclear", False)),
])
def test_classify_probe_block_pages_and_tool_lists(rec, want):
    assert E.classify_probe(rec) == want


@pytest.mark.parametrize("obs,label", [
    (("open", False), "WEAK"), (("static", False), "WEAK"), (("oauth", True), "STRONG"),
    (("oauth", False), "MODERATE"),
])
def test_observation_labels(obs, label):
    now = datetime.now(timezone.utc)
    lab, ev = E.auth_from_observation(*obs, now)
    assert lab == label and "Observed on" in ev and "no login attempted" in ev


def test_unclear_and_stale_observations_do_not_fill():
    assert E.auth_from_observation("unclear", False, None) is None
    assert E.auth_from_observation("bogus", True, None) is None
    old = datetime.now(timezone.utc) - timedelta(days=E.OBS_MAX_AGE_DAYS + 1)
    assert E.auth_from_observation("open", False, old) is None
    naive = datetime.utcnow()
    assert E.auth_from_observation("open", False, naive)[0] == "WEAK"


def test_listing_claim_alone_never_fills_auth():
    """Listing says api key; with no observation the label stays UNKNOWN."""
    out, ev = E.overlay({"auth_strength": "UNKNOWN"}, "pulsemcp", "n", _meta("api_key"), None)
    assert out["auth_strength"] == "UNKNOWN" and not ev


def test_observation_beats_listing():
    out, _ = E.overlay({"auth_strength": "UNKNOWN"}, "pulsemcp", "n", _meta("api_key"), ("oauth", True, None))
    assert out["auth_strength"] == "STRONG"


@pytest.mark.parametrize("url,want", [
    ("https://H.Example/mcp/", "https://h.example/mcp"),
    ("https://h.example:8443/mcp?x=1#f", "https://h.example:8443/mcp"),
    ("ftp://h.example/mcp", None), ("not a url", None), (None, None), ("https:///mcp", None),
])
def test_norm_endpoint(url, want):
    assert E.norm_endpoint(url) == want


def test_listing_endpoints_dedup():
    m = json.dumps({"remotes": [{"url": "https://h.example/mcp/"}, {"url": "https://h.example/mcp"}, "x"]})
    assert E.listing_endpoints("https://github.com/a/b", m) == ["https://h.example/mcp", "https://github.com/a/b"]


def test_find_observation_fails_open():
    class Boom:
        def begin_nested(self):
            raise RuntimeError("no table")
    assert E.find_observation(Boom(), "sid", None, None) is None


def test_loader_dry_run(tmp_path, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("lao", "tools/auth_obs/load_auth_observations.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    f = tmp_path / "r.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in (OPEN, OAUTH_PKCE, {**STATIC, "url": "https://s.example/m"}))
                 + "\nnot json\n")
    assert mod.main([str(f), "--observed-at", "2026-12-17T00:21:00Z", "--sweep", "t"]) == 0
    out = capsys.readouterr().out
    assert '"rows": 2' in out and '"bad": 1' in out and "DRY RUN" in out   # same endpoint: last wins


def test_find_observation_prefers_exact_sid_with_null_safe_order():
    class Cap:
        sql = None
        def begin_nested(self):
            import contextlib
            return contextlib.nullcontext()
        def execute(self, stmt, params):
            Cap.sql = str(stmt)
            class R:
                def first(self_inner):
                    return None
            return R()
    assert E.find_observation(Cap(), "sid", "https://h.example/mcp", None) is None
    assert "COALESCE(server_id = :sid, false) DESC" in Cap.sql


@pytest.mark.parametrize("obs,headline", [
    (("open", False), "No sign-in required (observed)"),
    (("static", False), "Static credential required (observed)"),
    (("oauth", True), None), (("oauth", False), None),
])
def test_auth_headlines(obs, headline):
    _, ev = E.overlay({"auth_strength": "UNKNOWN"}, "x", "n", None, obs + (None,))
    assert E.phrase("auth_strength", ev) == headline
