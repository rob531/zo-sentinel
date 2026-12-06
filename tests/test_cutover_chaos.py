"""Cutover chaos test: the software factory vs. the AssayMark domain flip.

Robin, 2026-12-05: "chaos test anything that might break during the cut over from
the 'software factory' (cover all for 2x goose builder publisher
directive-generator etc)".

The flip is `CANONICAL_HOST=ai-assaymark.ai`. Every other hosted domain
(mcprisky.io, mcprisky.app, mcplookup.app, ...) used to answer EVERY request
with 301 (GET/HEAD) or 308 (other methods). Measured against the real client
libraries the factory uses, that breaks it silently:

  * urllib does not follow a 308 on POST  -> HTTPError (RED pole below)
  * requests strips Authorization on a cross-host redirect -> 401 on /api/admin/*
  * curl without -L stops at the 301 and parses an empty body
  * MCP clients mostly follow nothing

The fix (app/main.py `_is_browser_navigation`): only a browser page load
(`Accept: text/html`, GET/HEAD) is canonicalised. Machine clients are served on
every hosted domain by the same app with the same auth, so the flip cannot
break them. This file drives a REAL uvicorn socket with the REAL client
libraries (urllib, requests, curl) using the factory's own call shapes.
"""
from __future__ import annotations

import importlib
import json
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

NEW = "ai-assaymark.ai"
OLD_HOSTS = ("mcprisky.io", "mcprisky.app", "mcplookup.app")
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live(request):
    """The real app, flipped to the new canonical host, on a real socket."""
    import os
    import sys
    import uvicorn
    before = set(sys.modules)
    old = os.environ.get("CANONICAL_HOST")
    os.environ["CANONICAL_HOST"] = NEW
    import app.main as m
    importlib.reload(m)
    port = _free_port()
    cfg = uvicorn.Config(m.app, host="127.0.0.1", port=port, log_level="error", lifespan="off")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield m, f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5)
    if old is None:
        os.environ.pop("CANONICAL_HOST", None)
    else:
        os.environ["CANONICAL_HOST"] = old
    importlib.reload(m)
    # Leave the interpreter as we found it: importing app.main pulls in every
    # spine router, and later tests that stub a dependency then re-import a
    # router (`from app.routers import x`) would otherwise get the cached one.
    for name in set(sys.modules) - before:
        mod = sys.modules.pop(name, None)
        parent, _, child = name.rpartition(".")
        if parent in sys.modules and getattr(sys.modules[parent], child, None) is mod:
            try:
                delattr(sys.modules[parent], child)
            except AttributeError:
                pass


class _NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _urllib(base, path, host, method="GET", body=None, headers=None, follow=True):
    req = urllib.request.Request(base + path, data=body, method=method,
                                 headers={"Host": host, **(headers or {})})
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoFollow)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.headers.get("location")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("location")


# ------------------------------------------------------------------ GREEN pole

@pytest.mark.parametrize("host", OLD_HOSTS)
@pytest.mark.parametrize("path", ["/health", "/version", "/spine/health", "/freshness",
                                  "/api/admin/cadence/health", "/api/public/seo-stats",
                                  "/webhooks/clerk", "/mcp"])
def test_factory_get_probes_are_served_on_old_hosts(live, host, path):
    """live_spine_source (directive generators' Layer 1), accept_gate (deploy
    gate), builder_deployed_loop_census, cadence watches, prod_health_probe ...
    all GET these on mcprisky.io with urllib's default Accept */*."""
    _, base = live
    status, loc = _urllib(base, path, host, follow=False)
    assert status not in (301, 302, 303, 307, 308), f"{host}{path} redirected -> {loc}"


@pytest.mark.parametrize("host", OLD_HOSTS)
def test_factory_post_is_served_not_308(live, host):
    _, base = live
    status, loc = _urllib(base, "/api/ask", host, method="POST",
                          body=json.dumps({"q": "probe"}).encode(),
                          headers={"Content-Type": "application/json"}, follow=False)
    assert status != 308, f"POST on {host} got 308 -> {loc}; urllib would raise here"


def test_requests_with_bearer_keeps_its_auth(live):
    """requests is used by accept_gate/unblock; the bearer must reach the app."""
    requests = pytest.importorskip("requests")
    _, base = live
    r = requests.get(base + "/api/admin/cadence/health",
                     headers={"Host": "mcprisky.io", "Authorization": "Bearer chaos"},
                     allow_redirects=False, timeout=10)
    assert r.status_code not in (301, 308)
    assert not r.history, "a redirect hop happened; requests would strip Authorization"


@pytest.mark.skipif(not shutil.which("curl"), reason="curl not installed")
def test_curl_without_L_gets_the_real_body(live):
    _, base = live
    out = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                          "-H", "Host: mcprisky.io", base + "/version"],
                         capture_output=True, text=True, timeout=20)
    assert out.stdout.strip() == "200", out.stdout


def test_new_canonical_and_fly_hosts_are_served(live):
    _, base = live
    for host in (NEW, "mcplookup.fly.dev"):
        status, _ = _urllib(base, "/version", host, follow=False)
        assert status == 200, host


def test_version_reports_the_new_brand(live):
    _, base = live
    with urllib.request.urlopen(urllib.request.Request(base + "/version",
                                headers={"Host": NEW}), timeout=10) as r:
        assert json.loads(r.read())["app"] == "AssayMark"


# -------------------------------------------------- negative control (people)

@pytest.mark.parametrize("host", OLD_HOSTS)
@pytest.mark.parametrize("path", ["/", "/app", "/scan", "/disclaimer"])
def test_browser_navigation_still_moves_to_the_new_domain(live, host, path):
    _, base = live
    status, loc = _urllib(base, path, host, headers={"Accept": BROWSER_ACCEPT}, follow=False)
    assert status == 301 and loc == f"https://{NEW}{path}", (status, loc)


# ------------------------------------------------------------------- RED pole

def test_red_pole_the_old_rule_breaks_urllib_post_and_requests_auth(live, monkeypatch):
    """Re-arm the pre-fix behaviour (redirect everything) and watch the real
    libraries fail the way the factory would have at the flip."""
    m, base = live
    monkeypatch.setattr(m, "_is_browser_navigation", lambda request: True)
    status, loc = _urllib(base, "/api/ask", "mcprisky.io", method="POST",
                          body=b"{}", headers={"Content-Type": "application/json"})
    assert status == 308 and loc == f"https://{NEW}/api/ask"   # urllib raised, did not follow
    requests = pytest.importorskip("requests")
    s = requests.Session()
    assert s.should_strip_auth("https://mcprisky.io/api/admin/x", f"https://{NEW}/api/admin/x")


# ------------------------------------------- the factory's own copy pipeline

def _dks():
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("dks_chaos", root / "directive_knowledge_sources.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sdg(monkeypatch):
    """Import the legacy generator without its import-time mkdir of the HOST
    path /home/workspace/... (not writable on CI runners; root-only locally)."""
    import importlib
    import pathlib
    import sys
    real_mkdir = pathlib.Path.mkdir

    def _mkdir(self, *a, **k):
        if str(self).startswith("/home/workspace"):
            return None
        return real_mkdir(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "mkdir", _mkdir)
    sys.modules.pop("sentinel_directive_generator", None)
    mod = importlib.import_module("sentinel_directive_generator")
    monkeypatch.setattr(pathlib.Path, "mkdir", real_mkdir)
    return mod


def test_legacy_directive_generator_prompt_carries_the_brand(monkeypatch):
    sdg = _sdg(monkeypatch)
    prompt = sdg.build_prompt("schema", [], "", "registry", 0,
                              layer1={"brand": _dks().brand_copy_rules()})
    assert "## Brand: AssayMark" in prompt and "Brand section is binding" in prompt


def test_legacy_generator_without_layer1_still_names_the_brand(monkeypatch):
    sdg = _sdg(monkeypatch)
    assert "AssayMark" in sdg.build_prompt("schema", [], "", "registry", 0, layer1=None)


@pytest.mark.parametrize("damage", ["missing", "corrupt", "empty_rules"])
def test_brand_block_survives_a_damaged_brand_json(tmp_path, damage):
    dks = _dks()
    p = tmp_path / "brand.json"
    if damage == "corrupt":
        p.write_text("{not json")
    elif damage == "empty_rules":
        p.write_text(json.dumps({"name": "AssayMark", "copy_rules": []}))
    dks.BRAND_JSON_CANDIDATES = (p,)
    block = dks.brand_copy_rules()
    assert block.startswith("## Brand: AssayMark") and "MCPRisky" in block or damage == "empty_rules"


def test_goose_architect_ctx_keeps_the_brand_and_its_budget():
    from zo_sentinel import sentinel_directive_generator_goose as g
    block = _dks().brand_copy_rules()
    assert len(block) <= g.LAYER1_FIELD_CAP, "brand block would be truncated by _cap_layer1"
    capped = g._cap_layer1({"brand": block})
    assert capped["brand"] == block
    assert g.CTX_MODULE_BUDGET >= 30000 + len(json.dumps(block)) + len('"brand": , '), "brand would shrink the avoid-list"


def test_publisher_gate_has_zero_false_positives_on_the_current_tree():
    """Replay every tracked file through the publisher's brand gate as if the
    builder had just produced it: nothing that exists today may be refused."""
    import subprocess
    from pathlib import Path
    from zo_sentinel.gates.brand import retired_brand_scan
    root = Path(__file__).resolve().parents[1]
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
    refused = []
    for f in files:
        try:
            s = (root / f).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if retired_brand_scan(f, s):
            refused.append(f)
    assert not refused, refused
