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
