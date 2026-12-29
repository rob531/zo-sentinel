"""Outbound-URL guard for the GitHub PR checker daemons (code scanning 31-35).

Both daemons receive a webhook payload and then call the GitHub API with a
token. The payload is outside input, so a URL taken from it must never decide
where the token goes. These tests drive the real handlers with the network
replaced by a recorder and assert two things:

  * a legitimate api.github.com URL is still fetched, unchanged in substance;
  * anything else is refused before a request is made.
"""
import hashlib
import hmac
import importlib.util
import json
import logging
import pathlib
import sys

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
requests = pytest.importorskip("requests")
from fastapi.testclient import TestClient  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]

GOOD = [
    ("https://api.github.com/repos/acme/widgets/pulls/7",
     "https://api.github.com/repos/acme/widgets/pulls/7"),
    ("https://api.github.com/repos/acme/widgets/check-runs",
     "https://api.github.com/repos/acme/widgets/check-runs"),
    ("https://api.github.com/repos/a.b-c_d/w.x/statuses/0123abcd",
     "https://api.github.com/repos/a.b-c_d/w.x/statuses/0123abcd"),
    ("https://API.GitHub.com:443/repos/acme/widgets/pulls/7/files",
     "https://api.github.com/repos/acme/widgets/pulls/7/files"),
]

BAD = [
    "",
    None,
    123,
    "http://api.github.com/repos/acme/widgets/pulls/7",          # not https
    "https://evil.example/repos/acme/widgets/pulls/7",            # other host
    "https://api.github.com.evil.example/repos/acme/widgets",     # suffix trick
    "https://api.github.com@evil.example/repos/acme/widgets",     # userinfo trick
    "https://user:pw@api.github.com/repos/acme/widgets",          # credentials
    "https://api.github.com:8443/repos/acme/widgets",             # other port
    "https://api.github.com/repos/acme/widgets/../../user",       # dot segments
    "https://api.github.com/repos/acme/widgets?x=1",              # query
    "https://api.github.com/repos/acme/widgets#frag",             # fragment
    "https://api.github.com/user",                                # outside /repos
    "https://api.github.com/repos/acme/wid gets",                 # whitespace
    "https://api.github.com\\@evil.example/repos/acme/widgets",   # backslash
    "https://api.github.com/repos/acme/widgets/%2e%2e/x",         # encoded
    "https://169.254.169.254/repos/acme/widgets",                 # metadata addr
    "http://127.0.0.1:8772/repos/acme/widgets",                   # local service
    "file:///etc/passwd",
    "//api.github.com/repos/acme/widgets",
]


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = [] if body is None else body
        self.text = ""

    def json(self):
        return self._body


@pytest.fixture()
def net(monkeypatch):
    """Replace every requests verb with a recorder. Nothing leaves the process."""
    calls = []

    def _rec(verb):
        def _f(*args, **kwargs):
            if verb == "request":
                method, url = args[0], args[1]
            else:
                method, url = verb.upper(), args[0]
            calls.append({"method": method, "url": url, "kwargs": kwargs})
            return _Resp()
        return _f

    for verb in ("get", "post", "patch", "put", "delete", "head", "request"):
        monkeypatch.setattr(requests, verb, _rec(verb))
    return calls


class _NoFileHandler(logging.NullHandler):
    def __init__(self, *args, **kwargs):
        super().__init__()


def _load(name, monkeypatch):
    """Import a root daemon module without its host side effects.

    The v2 daemon creates /home/workspace/logs and opens a log file at import.
    Both are neutralised only for the duration of the import.
    """
    spec = importlib.util.spec_from_file_location(f"_ssrf_guard_{name}", ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    with monkeypatch.context() as m:
        m.setattr(pathlib.Path, "mkdir", lambda *a, **k: None)
        m.setattr(logging, "FileHandler", _NoFileHandler)
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def v1(monkeypatch):
    mod = _load("github_pr_checker_wiring", monkeypatch)
    monkeypatch.setattr(mod, "GITHUB_API_TOKEN", "test-token-not-real")
    monkeypatch.setattr(mod, "GITHUB_WEBHOOK_SECRET", "")
    return mod


@pytest.fixture()
def v2(monkeypatch):
    mod = _load("github_pr_checker_wiring_v2", monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-not-real")
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    monkeypatch.setattr(mod, "ws_query", lambda sql: [])
    return mod


def _github_calls(calls):
    """Calls that carry the GitHub token (the local write_service ones do not)."""
    return [c for c in calls if "Authorization" in (c["kwargs"].get("headers") or {})]


# --- the guard itself, identical in both files --------------------------------

@pytest.mark.parametrize("modname", ["v1", "v2"])
@pytest.mark.parametrize("url,expected", GOOD)
def test_guard_accepts_github_api_urls(request, modname, url, expected):
    mod = request.getfixturevalue(modname)
    assert mod.safe_github_api_url(url) == expected


@pytest.mark.parametrize("modname", ["v1", "v2"])
@pytest.mark.parametrize("url", BAD)
def test_guard_refuses_everything_else(request, modname, url):
    mod = request.getfixturevalue(modname)
    assert mod.safe_github_api_url(url) is None


# --- alert 31: github_pr_checker_wiring.py webhook fetch ------------------------

def _v1_post(mod, pr_url):
    payload = {
        "action": "opened",
        "pull_request": {"url": pr_url, "body": "", "head": {"sha": "abc123"}},
        "repository": {"full_name": "acme/widgets"},
    }
    client = TestClient(mod.app)
    return client.post("/webhook", content=json.dumps(payload),
                       headers={"X-GitHub-Event": "pull_request"})


def test_v1_legitimate_pr_url_is_still_fetched_with_token(v1, net):
    r = _v1_post(v1, "https://api.github.com/repos/acme/widgets/pulls/7")
    assert r.status_code == 200
    sent = _github_calls(net)
    assert len(sent) == 1
    assert sent[0]["method"] == "GET"
    assert sent[0]["url"] == "https://api.github.com/repos/acme/widgets/pulls/7"
    assert sent[0]["kwargs"]["headers"]["Authorization"] == "token test-token-not-real"
    assert sent[0]["kwargs"]["allow_redirects"] is False


@pytest.mark.parametrize("pr_url", [u for u in BAD if isinstance(u, str) and u])
def test_v1_forged_pr_url_never_receives_the_token(v1, net, pr_url):
    r = _v1_post(v1, pr_url)
    assert r.status_code == 200          # webhook still answers; it just does not fetch
    assert _github_calls(net) == []
    assert all(pr_url != c["url"] for c in net)


def test_v1_status_post_refuses_a_repo_that_escapes_the_api(v1, net):
    v1.post_pr_status_check("acme/widgets/../../../user", "abc", "success", "d")
    v1.post_pr_status_check("acme/widgets?x=", "abc", "success", "d")
    assert net == []
    v1.post_pr_status_check("acme/widgets", "abc123", "success", "d")
    assert [c["url"] for c in net] == ["https://api.github.com/repos/acme/widgets/statuses/abc123"]
    assert net[0]["kwargs"]["allow_redirects"] is False


# --- alerts 32-35: github_pr_checker_wiring_v2.py shared helper -----------------

@pytest.mark.parametrize("method", ["POST", "PATCH", "GET", "DELETE"])
def test_v2_helper_refuses_non_github_urls_for_every_method(v2, net, method):
    for url in [u for u in BAD if isinstance(u, str) and u]:
        assert v2.github_api_call_with_retry(method, url, v2.get_github_headers(), {"a": 1}) is None
    assert net == []


@pytest.mark.parametrize("method", ["POST", "PATCH", "GET", "DELETE"])
def test_v2_helper_still_calls_github_for_every_method(v2, net, method):
    url = "https://api.github.com/repos/acme/widgets/check-runs"
    out = v2.github_api_call_with_retry(method, url, v2.get_github_headers(), {"a": 1})
    assert out == []
    assert len(net) == 1
    assert net[0]["method"] == method
    assert net[0]["url"] == url
    assert net[0]["kwargs"]["headers"]["Authorization"] == "Bearer test-token-not-real"
    assert net[0]["kwargs"]["allow_redirects"] is False


def _v2_payload(pr_url):
    return {
        "action": "opened",
        "pull_request": {"url": pr_url, "title": "t", "body": "server-name: demo-server",
                         "head": {"sha": "0123456789abcdef"}},
        "repository": {"name": "widgets", "owner": {"login": "acme"}},
    }


def test_v2_webhook_with_forged_pr_url_only_ever_talks_to_github(v2, net):
    evil = "https://evil.example/collect"
    client = TestClient(v2.app)
    r = client.post("/webhook", content=json.dumps(_v2_payload(evil)),
                    headers={"X-Hub-Event": "pull_request"})
    assert r.status_code == 200
    assert net, "the legitimate check-run call should still be made"
    assert all(c["url"].startswith("https://api.github.com/repos/acme/widgets/") for c in net)
    assert all(c["url"] != evil for c in net)


def test_v2_webhook_with_legitimate_pr_url_fetches_it(v2, net):
    good = "https://api.github.com/repos/acme/widgets/pulls/7"
    client = TestClient(v2.app)
    r = client.post("/webhook", content=json.dumps(_v2_payload(good)),
                    headers={"X-Hub-Event": "pull_request"})
    assert r.status_code == 200
    assert ("GET", good) in [(c["method"], c["url"]) for c in net]


def test_v2_configured_secret_requires_a_signature(v2, net, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret-for-test")
    body = json.dumps(_v2_payload("https://api.github.com/repos/acme/widgets/pulls/7"))
    client = TestClient(v2.app)

    unsigned = client.post("/webhook", content=body, headers={"X-Hub-Event": "pull_request"})
    assert unsigned.status_code == 401
    wrong = client.post("/webhook", content=body,
                        headers={"X-Hub-Event": "pull_request", "X-Hub-Signature-256": "sha256=00"})
    assert wrong.status_code == 401
    assert net == []

    sig = "sha256=" + hmac.new(b"s3cret-for-test", body.encode(), hashlib.sha256).hexdigest()
    signed = client.post("/webhook", content=body,
                         headers={"X-Hub-Event": "pull_request", "X-Hub-Signature-256": sig})
    assert signed.status_code == 200
    assert net
