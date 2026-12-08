"""/mcp browser access from Hugging Face Spaces: path-scoped, credential-less CORS."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app import mcp_endpoint as M

HF = "https://robincraib-assaymark-lookup.static.hf.space"
PREFLIGHT = {"Access-Control-Request-Method": "POST",
             "Access-Control-Request-Headers": "content-type,accept"}


def _client():
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=["https://ai-assaymark.ai"],
                       allow_methods=["*"], allow_headers=["*"], allow_credentials=True)
    app.middleware("http")(M.public_mcp_cors)       # same order as app/main.py
    app.include_router(M.router)

    @app.post("/api/other")
    def other():
        return {"ok": True}
    return TestClient(app)


def test_hf_preflight_allowed_without_credentials():
    r = _client().options("/mcp", headers={"Origin": HF, **PREFLIGHT})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == HF
    assert "access-control-allow-credentials" not in r.headers


def test_hf_post_gets_origin_header_and_no_credentials():
    r = _client().post("/mcp", headers={"Origin": HF},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == HF
    assert "access-control-allow-credentials" not in r.headers
    assert {t["name"] for t in r.json()["result"]["tools"]} == {"search_servers", "get_assessment"}


def test_other_origins_and_paths_keep_site_policy():
    c = _client()
    # Lookalike and non-https origins are not let through on /mcp.
    for bad in ("https://evil.com", "http://x.hf.space", "https://x.hf.space.evil.com", "https://hf.space"):
        assert c.options("/mcp", headers={"Origin": bad, **PREFLIGHT}).status_code == 400
    # An HF origin gets nothing on any other path.
    r = c.options("/api/other", headers={"Origin": HF, **PREFLIGHT})
    assert r.status_code == 400
    # The site's own origin is unchanged (credentials still allowed there).
    r = c.options("/mcp", headers={"Origin": "https://ai-assaymark.ai", **PREFLIGHT})
    assert r.status_code == 200 and r.headers.get("access-control-allow-credentials") == "true"


# --- adversarial pass (2026-12-07, before first deploy) ----------------------
def test_origin_match_is_exact_and_anchored():
    ok = ("https://a.hf.space", "https://robincraib-assaymark-lookup.static.hf.space")
    bad = ("https://a.hf.space\n", "https://a.hf.space/", "https://a.hf.space:444", "https://A.hf.space",
           "https://a.b.hf.space", "https://.hf.space", "https://-a.hf.space", "null", "",
           "https://a.hf.space.evil.com", "https://evilhf.space", "https://a.hf-space.com",
           "https://a.static.hf.space.evil.com", "http://a.static.hf.space", "https://a.hf.space%0a")
    for o in ok:
        assert M.PUBLIC_MCP_ORIGIN_RE.fullmatch(o), o
    for o in bad:
        assert not M.PUBLIC_MCP_ORIGIN_RE.fullmatch(o), repr(o)


def test_credentialed_and_auth_header_preflights_get_no_credentials():
    c = _client()
    r = c.options("/mcp", headers={"Origin": HF, "Access-Control-Request-Method": "POST",
                                   "Access-Control-Request-Headers": "content-type,authorization"})
    # authorization is not in the allowed header list, so the browser refuses to send it
    assert "authorization" not in r.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in r.headers
    assert r.headers["access-control-allow-methods"] == "POST, OPTIONS"


def test_only_exact_mcp_path_is_opened():
    c = _client()
    for path in ("/mcp/", "/MCP", "/mcp/x", "/api/other"):
        r = c.options(path, headers={"Origin": HF, **PREFLIGHT})
        assert r.headers.get("access-control-allow-origin") != HF, path


def test_vary_origin_appended_not_overwritten():
    app = FastAPI()
    app.middleware("http")(M.public_mcp_cors)

    @app.post("/mcp")
    def mcp():
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": 1}, headers={"Vary": "Accept-Encoding"})
    r = TestClient(app).post("/mcp", headers={"Origin": HF}, json={})
    vary = [v.strip().lower() for v in r.headers["vary"].split(",")]
    assert "accept-encoding" in vary and "origin" in vary
    assert r.headers["access-control-allow-origin"] == HF
