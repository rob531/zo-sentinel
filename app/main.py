# idempotency: attestation_refresher_wired v1
"""FastAPI application assembly -- the deployable entrypoint (uvicorn app.main:app).
Mounts auth + RBAC demo routes + health, and best-effort mounts any factory-built
feature router that exposes `router` (loose/unbuilt ones are skipped, never block boot).
"""
from __future__ import annotations
from contextlib import asynccontextmanager

import logging
import pathlib
import threading

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler as _default_http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

from . import auth, clerk_webhook
from .db import init_db
from .rbac import require_role
from .security import Principal, get_principal
from .settings import settings

# Factory-built routers are no longer hand-listed here. The SOA spine
# (services/active/ -> app/_spine_generated.py) is the source of truth; see below.
# Census parity (do NOT delete without updating tools/reachability_deferred.json):
# these siblings are DOCUMENTED-UNMOUNTED and were named in the old list's comments.
# Keeping the names here holds the reachability census delta-neutral across this
# refactor -- their triage (mount / redirect / delete) is Step 6, not this PR:
#   freshness_gate  scorecard_badge_api  threat_intel_reference_api  server_threat_intel_status_api


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.is_prod:        # dev/CI: ensure tables (Alembic owns prod schema)
        init_db()
    # Start attestation_refresher in a background thread so it does not block
    # uvicorn startup.  The daemon heartbeats to service_health every <=60 s
    # (PRODUCT_SPEC §6) and the loop is inside run(), not here.
    #
    # BEST-EFFORT, NEVER FATAL. This module is a host-side daemon and is not in
    # the Dockerfile COPY list, so `import attestation_refresher` raises
    # ModuleNotFoundError inside the deployed image. Because the import sat
    # unguarded in lifespan, an OPTIONAL background task became a MANDATORY
    # startup import: gunicorn workers exited with code 3, both Fly machines
    # crash-looped (restart_count=10) and the edge served 502 until the release
    # was rolled back (v97 -> v98, ~3.7 min outage, 2026-09-22T20:11Z).
    #
    # This restores the invariant this module's own docstring states: optional
    # pieces are skipped, never block boot. It deliberately does NOT decide
    # WHERE the refresher should run -- see the open question in FOLLOWUPS.md.
    try:
        import attestation_refresher

        threading.Thread(target=attestation_refresher.run, daemon=True).start()
    except Exception:  # noqa: BLE001 -- an optional daemon must never halt the API
        logging.getLogger(__name__).warning(
            "attestation_refresher not started; continuing without it", exc_info=True
        )
    # FU-667: start the moat-freshness shared-snapshot refreshers at boot so the
    # first user request serves 200 from freshness_stats instead of a ~460s cold
    # compute. Every worker starts a refresher, but each uses a Postgres advisory
    # lock so only ONE computes at a time fleet-wide (no per-worker pile-up).
    # BEST-EFFORT: the routes also lazy-start on first hit, so a failure here
    # never blocks boot and never blinds the surface.
    try:
        import scoring_freshness_surface
        import registry_freshness_api
        import registry_source_freshness_report_api
        import freshness_policy_api

        scoring_freshness_surface._snapshot.start()
        registry_freshness_api._snapshot.start()
        registry_source_freshness_report_api._snapshot.start()
        freshness_policy_api._served_snapshot.start()
    except Exception:  # noqa: BLE001 -- optional warmers must never halt the API
        logging.getLogger(__name__).warning(
            "freshness snapshot refreshers not started at boot; routes will lazy-start",
            exc_info=True,
        )
    # Keep the /api/facets cache warm on boot and periodically in the background
    # so user hits never trigger synchronous GROUP BYs over 600k+ registry rows.
    # Runs best-effort and stops cleanly on worker shutdown.
    _facets_stop = None
    try:
        from facet_enum_service import start_periodic_refresher

        _facets_stop = start_periodic_refresher(interval_secs=1800)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "facets periodic refresher not started; route will lazy-compute", exc_info=True
        )
    # FU-1902: warm the per-saved-perspective aggregate cache on boot so curated
    # Perspectives (whose facet fan-out can exceed the request read budget -> 503)
    # serve from the precomputed snapshot. One elected worker computes fleet-wide
    # (advisory lock); the route peeks O(1) and falls back to the live path on a
    # cold snapshot. BEST-EFFORT: never blocks boot, and peek() lazy-starts it too.
    try:
        from perspective_query_api import _PERSPECTIVE_AGG

        _PERSPECTIVE_AGG.start()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "perspective aggregate refresher not started; route will fall back to live",
            exc_info=True,
        )
    # r11-114: /servers/axis-distribution default view from a snapshot (two full
    # scans of mcp_llm_axis_scores per live call). Same best-effort contract.
    try:
        from server_axis_score_distribution_api import _snapshot as _AXIS_DIST

        _AXIS_DIST.start()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "axis-distribution refresher not started; route will fall back to live",
            exc_info=True,
        )
    # Auto-invite real people from the Clerk waitlist when Clerk is in
    # sign_up_mode=waitlist (idles in public mode). Free Backend API only; filters
    # junk and caps per run. One worker per machine via a file lock. Disable
    # with WAITLIST_AUTO_INVITE=0. BEST-EFFORT: never blocks boot.
    try:
        from .waitlist_invite import start_background as _start_waitlist_invite

        _start_waitlist_invite()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "waitlist auto-invite not started; continuing without it", exc_info=True
        )
    try:
        yield
    finally:
        if _facets_stop is not None:
            _facets_stop.set()


app = FastAPI(title=settings.APP_NAME, version="0.1.0", lifespan=lifespan)
from urllib.parse import unquote_to_bytes as _unquote_to_bytes  # noqa: E402


class RejectNulMiddleware:
    """Answer 400 to a URL that carries a NUL byte, before any route runs (r11-28).

    PostgreSQL text cannot hold U+0000, and psycopg raises ValueError ("A string
    literal cannot contain NUL") when one is bound. That is not a DBAPI error, so
    nothing maps it and it surfaced as HTTP 500. Measured on prod 2026-12-22:
    /servers/search?q=%00 (also ?registry_source=%00, ?risk_tier=%00) and
    /entity/%00 -> 500. A NUL is never a valid server id, name or filter, so the
    request is refused as the client error it is. Only the path and the query
    string are checked (both percent-decoded); bodies are never read, so webhook
    deliveries are unaffected. The response body echoes nothing from the request.

    Registered FIRST, so it is the innermost middleware: CORS adds its headers to
    the 400, and HeadRequestMiddleware has already turned HEAD into GET and drops
    the body. The HEAD branch below still sends no body if it is ever reached.
    """

    _BODY = b'{"detail":"the URL must not contain a NUL (%00) byte"}'

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and (
                "\x00" in (scope.get("path") or "")
                or b"\x00" in _unquote_to_bytes(scope.get("raw_path") or b"")
                or b"\x00" in _unquote_to_bytes(scope.get("query_string") or b"")):
            await send({"type": "http.response.start", "status": 400,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(self._BODY)).encode())]})
            body = b"" if scope.get("method") == "HEAD" else self._BODY
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return
        await self.app(scope, receive, send)


app.add_middleware(RejectNulMiddleware)


# Unauthenticated routes that parse a request body, and the most each may read
# (r11-82). Exact paths only; longest-prefix logic would let a new route inherit
# a small cap by accident. Any path not listed gets _BODY_CAP_DEFAULT below
# (r11-84). /api/funnel and /api/csp-report cap inside their handlers.
_BODY_CAPS = {
    "/mcp": 65536,              # JSON-RPC; a 20-message batch is a few KB
    "/auth/register": 16384,
    "/auth/login": 16384,
    "/auth/refresh": 16384,
    # Raw bytes read before svix verify (r11-83). Clerk user events are a few KB
    # (user metadata is capped at 8 KB combined) and 1 MiB is Svixs own payload
    # ceiling, so a real delivery is never refused, while a 400 MB unsigned POST is no longer
    # buffered whole into a <1 GB worker just to fail its signature.
    "/webhooks/clerk": 1048576,
}
_BODY_CAP_PREFIXES = (("/auth/oauth/", 16384),)  # /auth/oauth/{provider}/callback
_BODY_CAP_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Every other write path (r11-84). FastAPI reads and parses a pydantic body
# BEFORE it runs the route's dependencies, so get_principal / require_admin
# routes (/api/scan, /api/ask, /api/disputes, /api/submit, /api/watchlist,
# /api/perspectives, /api/admin/*, PUT /servers/{id}/verdict ...) parsed an
# unauthenticated body of any size and only then answered 401. The largest real
# body on any of them is an /api/scan config of at most 50 entries (tens of KB),
# so 1 MiB never refuses a real request. A new route that needs more must add
# its own row above; the default fails closed, not open.
_BODY_CAP_DEFAULT = 1048576
# Beacons that stream-cap inside their handlers and answer 204 to any body;
# left to their own (smaller) caps so that contract is unchanged.
_BODY_CAP_SELF = frozenset({"/api/funnel", "/api/csp-report"})


def _body_cap_for(path: str):
    if path in _BODY_CAPS:
        return _BODY_CAPS[path]
    for prefix, cap in _BODY_CAP_PREFIXES:
        if path.startswith(prefix):
            return cap
    if path in _BODY_CAP_SELF:
        return None
    return _BODY_CAP_DEFAULT


class BodyCapMiddleware:
    """Refuse an oversized body on the unauthenticated routes in _BODY_CAPS (r11-82, r11-83).

    POST /mcp read `await request.body()` with no limit, and the /auth/* routes
    take pydantic bodies, which the framework reads and parses whole before the
    handler runs. Nothing else caps a body (gunicorn/uvicorn defaults, no Fly
    concurrency limit), so one large unauthenticated POST could take a <1 GB worker
    to OOM, the r11-79 /api/funnel defect on five more routes.

    For a capped path this reads at most cap+1 bytes (a declared Content-Length
    over the cap is refused before reading anything; a chunked body is counted as
    it arrives) and answers 413 without calling the app. A body within the cap is
    replayed to the app unchanged, so handlers see the same bytes. Any other
    write path gets _BODY_CAP_DEFAULT (r11-84); only the self-capping beacons in
    _BODY_CAP_SELF and non-write methods pass through with their body unread.
    """

    _BODY = b'{"detail":"request body too large"}'

    def __init__(self, app):
        self.app = app

    async def _refuse(self, scope, send):
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(self._BODY)).encode()),
                                (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": self._BODY, "more_body": False})

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") not in _BODY_CAP_METHODS:
            return await self.app(scope, receive, send)
        path = scope.get("path") or ""
        root = scope.get("root_path") or ""
        if root and path.startswith(root):  # ASGI: path includes root_path
            path = path[len(root):] or "/"
        cap = _body_cap_for(path)
        if cap is None:
            return await self.app(scope, receive, send)
        for name, value in scope.get("headers") or []:
            if name.lower() == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    return await self._refuse(scope, send)
                if declared < 0 or declared > cap:
                    return await self._refuse(scope, send)
        buf = bytearray()
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                # The client is gone; still answer, so an outer BaseHTTPMiddleware
                # does not raise "No response returned." The send is a no-op.
                return await self._refuse(scope, send)
            buf += message.get("body", b"")
            if len(buf) > cap:
                return await self._refuse(scope, send)
            if not message.get("more_body", False):
                break
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(buf), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


app.add_middleware(BodyCapMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS or ["*"],
    allow_methods=["*"], allow_headers=["*"], allow_credentials=True,
)
# Registered after CORSMiddleware so it sits outside it: it answers /mcp preflights from
# Hugging Face Spaces (credential-less) before the site-wide allowlist can reject them.
from .mcp_endpoint import public_mcp_cors as _public_mcp_cors  # noqa: E402

app.middleware("http")(_public_mcp_cors)


class HeadRequestMiddleware:
    """Answer HEAD wherever GET is served (RFC 9110 s9.3.2).

    FastAPI's ``@app.get`` / ``@router.get`` routes register GET only -- unlike a
    plain Starlette ``Route``, FastAPI does NOT auto-add HEAD. So the entire public
    crawlable surface (/, /robots.txt, /llms.txt, /sitemap.xml, /sitemaps/{s}.xml,
    /s/{id}, /badge/{id}.svg, /static/*, the social-card image) answered 405 to a
    HEAD request while GET returned 200. That trips SEO site-auditors and link /
    uptime checkers (which probe with HEAD), social-card unfurlers that HEAD the
    og:image first, and the standard ``curl -I`` debugging path.

    It serves a HEAD by dispatching the request to the GET handler and returning
    its status + headers (including the Content-Length GET would send) with the
    body dropped, exactly as HEAD requires. GET is never touched, so the change is
    non-regressive; methods other than HEAD (e.g. a genuinely unsupported DELETE)
    still reach the router and still 405. It only needs to sit above the router
    (it does) -- the later security/vanity/traffic middlewares wrap it, which is
    fine: _vanity_redirect already handles HEAD and the others are method-agnostic.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "HEAD":
            await self.app(scope, receive, send)
            return
        get_scope = dict(scope, method="GET")
        body_sent = False

        async def send_headers_only(message):
            nonlocal body_sent
            if message["type"] == "http.response.body":
                # Collapse the GET body to a single empty, final frame (HEAD has none);
                # the response-start headers, incl. Content-Length, are forwarded as-is.
                if not body_sent:
                    body_sent = True
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send(message)

        await self.app(get_scope, receive, send_headers_only)


# Registered above the router so it rewrites HEAD -> GET before CORS/mcp-CORS and
# routing run, so every GET route answers HEAD without opting in route by route.
app.add_middleware(HeadRequestMiddleware)


class ForwardedProtoUpgradeMiddleware:
    """Stop redirects built from the request URL from downgrading https to http (r11-09).

    Fly terminates TLS and forwards plain HTTP to the machine. gunicorn's
    UvicornWorker trusts X-Forwarded-Proto only from 127.0.0.1, and Fly's proxy
    connects from its private network, so every request reached the app with
    scope["scheme"] == "http". Starlette's trailing-slash redirect builds its
    Location from that scope. Measured 2026-12-21 on prod:
    GET https://ai-assaymark.ai/badge -> 307 Location: http://ai-assaymark.ai/badge/
    (also /s, /scan/, /dispute/), i.e. a cleartext hop and an extra 301 back.

    Scope of the fix (trust boundary): it ONLY upgrades the scheme, http -> https
    (ws -> wss), and only when the first X-Forwarded-Proto token is exactly
    "https". It never downgrades and never touches client/host, so the client IP
    stays anchored on Fly-Client-IP (public_pages) rather than on a
    client-controllable X-Forwarded-For, which a blanket
    --forwarded-allow-ips='*' would have changed. A spoofed header can only make a
    redirect point at https, which force_https serves anyway. No header, an empty
    one, or any other value leaves the scheme unchanged (no inference).
    """

    _UPGRADE = {"http": "https", "ws": "wss"}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket") and scope.get("scheme") in self._UPGRADE:
            proto = b""
            for k, v in scope.get("headers") or ():
                if k == b"x-forwarded-proto":
                    proto = v
                    break
            if proto.split(b",")[0].strip().lower() == b"https":
                scope = dict(scope, scheme=self._UPGRADE[scope["scheme"]])
        await self.app(scope, receive, send)


app.add_middleware(ForwardedProtoUpgradeMiddleware)


# --- Browser 404 page (r10-89) ----------------------------------------------
# A person who follows a stale link or mistypes a URL got FastAPI's raw
# `{"detail":"Not Found"}` JSON, with no way back to the site. This serves a
# small HTML page instead, but ONLY when all of these hold, so no API contract
# moves:
#   * the router matched NO route (scope has no "endpoint"); a 404 a handler
#     raised itself (unknown server id, missing record) keeps its own body;
#   * the method is GET (HEAD arrives here as GET via HeadRequestMiddleware);
#   * the client explicitly accepts text/html (browsers do; curl, fetch(),
#     SDKs and MCP clients send */* or application/json and keep JSON);
#   * the path is not an API/machine prefix.
# Status stays 404 and the page is noindex, so crawlers never index it.
# Matched on whole path segments: "/mcp" covers /mcp and /mcp/..., never /mcpx.
_JSON_404_PREFIXES = ("/api", "/mcp", "/v1", "/rbac", "/auth", "/spine", "/static",
                      "/webhooks", "/.well-known", "/probes", "/registry", "/disputes",
                      "/entity", "/search")


def _accepts_html(accept: str) -> bool:
    """True iff a media range in Accept is exactly text/html with q > 0."""
    for part in accept.lower().split(","):
        fields = [f.strip() for f in part.split(";")]
        if fields[0] != "text/html":
            continue
        q = 1.0
        for f in fields[1:]:
            if f.startswith("q="):
                try:
                    q = float(f[2:])
                except ValueError:
                    q = 0.0
        if q > 0:
            return True
    return False

_NOT_FOUND_HTML = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    '<meta name="robots" content="noindex"><title>Page not found: AssayMark</title>'
    '<link rel="stylesheet" href="/static/tokens.css">'
    "<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;"
    "padding:0 1rem;line-height:1.5}a{color:inherit}</style></head><body><main>"
    '<a class="brand" href="/">AssayMark</a><h1>Page not found</h1>'
    "<p>There is no page at this address. It may have moved, or the link may be mistyped.</p>"
    '<ul><li><a href="/">Home</a></li><li><a href="/scan">Scan an agent protocol server</a></li>'
    '<li><a href="/dispute">Dispute or correct a listing</a></li>'
    '<li>Agents and scripts: start at <a href="/llms.txt">/llms.txt</a></li></ul>'
    "</main></body></html>"
)


def _wants_html_404(request: Request) -> bool:
    if request.method != "GET" or request.scope.get("endpoint") is not None:
        return False
    path = request.url.path
    if any(path == p or path.startswith(p + "/") for p in _JSON_404_PREFIXES):
        return False
    return _accepts_html(request.headers.get("accept", ""))


@app.exception_handler(StarletteHTTPException)
async def _http_exception_with_browser_404(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and _wants_html_404(request):
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404,
                            headers={"X-Robots-Tag": "noindex", "Cache-Control": "no-store"})
    return await _default_http_exception_handler(request, exc)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME, "env": settings.ENV}


@app.get("/rbac/whoami")
def whoami(principal: Principal = Depends(get_principal)):
    return principal


@app.get("/rbac/admin/ping")
def admin_ping(principal: Principal = Depends(require_role("admin"))):
    return {"ok": True, "as": principal.role}


app.include_router(auth.router)
app.include_router(clerk_webhook.router)

# Public, crawlable surfaces (launch plan Phase 1): /s/{id}, /badge, sitemap, robots, llms.txt.
from . import public_pages as _public_pages
app.include_router(_public_pages.router)
from . import mcp_endpoint as _mcp_endpoint  # public read-only MCP lookup at POST /mcp
app.include_router(_mcp_endpoint.router)
from . import skill_check as _skill_check  # skill file check sheets; 404 unless SKILL_CHECK=1
app.include_router(_skill_check.router)

_STATIC = pathlib.Path(__file__).parent / "static"

import os as _os

from app.build_badge import inject as _inject_build_badge


def _compute_scored_server_count() -> int | None:
    """Scored servers, one per identity: the per-listing scored count minus scored
    alias listings (0018). Runs off the request path (see _SCORED_COUNT)."""
    from sqlalchemy import text as _text
    from .db import SessionLocal as _SessionLocal
    from .identity import alias_tier_counts, is_scored_tier

    with _SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        n = db.execute(_text(
            "SELECT count(*) FROM mcp_server_registry r "
            "WHERE r.risk_tier IS NOT NULL AND lower(r.risk_tier) <> 'unassessed'")).scalar()
        aliases = sum(c for t, c in alias_tier_counts(db).items() if is_scored_tier(t))
    n = int(n or 0) - aliases
    return n if n > 0 else None


from .bg_value import BackgroundValue as _BackgroundValue

# Pages read the last good count; a stale one refreshes in the background, so a
# slow or overloaded DB never holds an HTML response (and never blanks the count).
_SCORED_COUNT = _BackgroundValue(_compute_scored_server_count, ttl=600.0, err_ttl=60.0,
                                 first_wait=1.5, name="scored_server_count")


def _get_scored_server_count() -> int | None:
    """Cached count of scored (non-unassessed) MCP servers for SSR. Never raises,
    never blocks longer than 1.5 s (cold process only); None if not yet known."""
    try:
        return _SCORED_COUNT.get()
    except Exception:  # noqa: BLE001 -- SSR fallback must never crash HTML routes
        return None


def _render(name: str, *, ssr_dashboard_stat: bool = False) -> str:
    html = (_STATIC / name).read_text(encoding="utf-8")
    html = html.replace("__CLERK_PK__", _os.getenv("CLERK_PUBLISHABLE_KEY", ""))
    need_scored = "__SCORED_COUNT__" in html or (
        ssr_dashboard_stat and "<!--__SSR_DASHBOARD_STAT__-->" in html
    )
    scored = _get_scored_server_count() if need_scored else None
    if "__SCORED_COUNT__" in html:
        html = html.replace(
            "__SCORED_COUNT__",
            f"{scored:,}" if (scored and scored > 0) else "live",
        )
    if "<!--__SSR_DASHBOARD_STAT__-->" in html:
        ssr_block = (
            f'<div class="cards" style="margin-bottom:.8rem">'
            f'<div class="stat"><div class="n">{scored:,}</div>'
            f'<div class="l">servers scored</div></div></div>'
            if (ssr_dashboard_stat and scored and scored > 0)
            else ""
        )
        html = html.replace("<!--__SSR_DASHBOARD_STAT__-->", ssr_block)
    # Stamp the build that served this page (app/build_badge.py). Injected here
    # rather than written into each static file: the version must come from the
    # IMAGE, and a literal in a checked-in .html is a number someone has to
    # remember to bump -- which is the failure mode, not the fix.
    return _inject_build_badge(html)



@app.get("/", response_class=HTMLResponse)
def consent_gate():
    """Clickwrap evaluation-only notice -- the assertion shown before site access."""
    return _render("landing.html")


@app.get("/disclaimer", response_class=HTMLResponse)
def disclaimer_page():
    # Bypasses _render (no Clerk key needed) -- but it is still a page someone
    # screenshots, so it is still stamped. Every HTML route or none.
    return _inject_build_badge(
        (_STATIC / "consent_gate.html").read_text(encoding="utf-8"))


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico():
    """Redirect legacy /favicon.ico requests to /favicon.svg."""
    return RedirectResponse(url="/favicon.svg", status_code=301)


@app.get("/.well-known/security.txt", response_class=PlainTextResponse, include_in_schema=False)
def security_txt():
    """RFC 9116 security.txt with dynamically computed 1-year expiry."""
    import datetime as _dt

    expires = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = "\n".join([
        "Contact: mailto:hello@ai-assaymark.ai",
        f"Expires: {expires}",
        "Canonical: https://ai-assaymark.ai/.well-known/security.txt",
        "Preferred-Languages: en",
        "Policy: https://ai-assaymark.ai/dispute",
        "",
    ])
    return PlainTextResponse(body, media_type="text/plain; charset=utf-8")

# --- SOA spine (FU-039/072; CofC 2026-07-23) --------------------------------
# Mounts are GENERATED at build time from services/active/ into
# app/_spine_generated.py by tools/generate_spine.py, and fail LOUD: CI raises
# via `generate_spine.py --strict`; prod boots anyway but records every outcome
# on app.state (surfaced at /spine/health) + logs. This REPLACES the old silent
# `except Exception: pass` loop -- the invisibility bug the reachability
# postmortem (FU-044) exists to kill. Source of truth is services/active/.
from ._spine_generated import include_spine
include_spine(app)  # boot-anyway in prod; strict raise is a CI-only gate


_STATIC_TOKENS_CSS = _STATIC / "tokens.css"
_STATIC_CHROME_CSS = _STATIC / "chrome.css"


def _serve_static_css(path: pathlib.Path):
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(
        path,
        media_type="text/css",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/static/tokens.css")
def static_tokens_css():
    """Serve shared design tokens CSS."""
    return _serve_static_css(_STATIC_TOKENS_CSS)


@app.get("/static/chrome.css")
def static_chrome_css():
    """Serve shared chrome CSS."""
    return _serve_static_css(_STATIC_CHROME_CSS)


def _combination_warning_on() -> bool:
    """Scan-page combination check. Off unless COMBINATION_WARNING=1 (switching it on is the owner's call)."""
    return _os.getenv("COMBINATION_WARNING", "0").strip() == "1"


@app.get("/static/combination_warning.js")
def static_combination_js():
    """The combination check itself. It runs in the visitor's browser; 404 while switched off."""
    if not _combination_warning_on():
        raise HTTPException(status_code=404)
    return FileResponse(_STATIC / "combination_warning.js", media_type="text/javascript",
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/static/combination_roles.json")
def static_combination_roles():
    """Public list of what well-known servers' own documentation says they do; 404 while switched off."""
    if not _combination_warning_on():
        raise HTTPException(status_code=404)
    return FileResponse(_STATIC / "combination_roles.json", media_type="application/json",
                        headers={"Cache-Control": "public, max-age=300"})


# The Postgres tables the freshness / registry / scoring read routes query.
_READ_SURFACE_TABLES = ("mcp_server_registry", "mcp_llm_axis_scores", "cadence_job_runs")


def _read_surface_health(timeout: float = 2.0) -> dict:
    """Runtime liveness of the backend the freshness / registry / scoring read
    routes actually query: Postgres, through app.db's engine.

    WHY THIS EXISTS (FU-667 / issue #6985): /spine/health 'ok' used to be
    import-health ONLY -- a router that MOUNTED fine still read ok=true even
    when the backend it calls was dead. #6990 first aimed this probe at :8772,
    but :8772 is the factory DuckDB write_service on the ZoComputer host and is
    not in the Fly image: on prod that probe could only read RED, so
    tools/accept_gate.py would have REJECTed every deploy. The two
    routes that called :8772 now read Postgres, so the probe follows them.

    Proves: Postgres answers and every read-surface table is readable (a dead
    DB or a lock held on one of them reads RED). Does NOT prove the corpus
    aggregates are fast -- a cold /freshness can still be slow, and that is
    query cost, which no redeploy or rollback fixes, so it is not gated here.

    Bounded twice so the health endpoint never inherits a hang: Postgres
    statement_timeout on each statement, and a thread join over the whole probe
    (which also covers the connect)."""
    import threading as _threading
    import time as _time
    from sqlalchemy import literal as _literal, select as _select, text as _text
    from . import models as _models  # noqa: F401 -- registers the tables on Base.metadata
    from .db import Base as _Base, engine as _engine

    outcome: dict = {}

    def _probe() -> None:
        try:
            with _engine.connect() as conn:
                if conn.dialect.name == "postgresql":
                    conn.execute(_text("SELECT set_config('statement_timeout', :ms, true)"),
                                 {"ms": str(int(timeout * 1000))})
                for name in _READ_SURFACE_TABLES:
                    table = _Base.metadata.tables[name]
                    conn.execute(_select(_literal(1)).select_from(table).limit(1))
            outcome["error"] = None
        except Exception as e:  # noqa: BLE001 -- health must always return
            outcome["error"] = f"{type(e).__name__}: {e}"

    started = _time.monotonic()
    worker = _threading.Thread(target=_probe, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        detail = f"no answer within {timeout}s"
    else:
        detail = outcome["error"]
    return {
        "ok": detail is None,
        "backend": _engine.dialect.name,
        "tables": list(_READ_SURFACE_TABLES),
        "latency_ms": round((_time.monotonic() - started) * 1000, 1),
        "detail": detail,
    }


@app.get("/spine/health")
def spine_health(deep: bool = True):
    """Visible mount status for the SOA spine -- the anti-invisibility surface.
    mounted / skipped_no_router / failures are recorded by include_spine().

    'ok' now folds in the RUNTIME read-surface probe (FU-667/#6985): a mounted
    router whose Postgres backend is dead no longer reads ok=true. `mount_ok`
    preserves the old import-health-only signal unchanged. Pass `?deep=false`
    for the fast mount-only path (no network call)."""
    st = app.state
    failures = getattr(st, "spine_mount_failures", [])
    mount_ok = not failures
    read_surface = _read_surface_health() if deep else None
    return {
        "ok": mount_ok and (read_surface is None or read_surface["ok"]),
        "mount_ok": mount_ok,
        "read_surface": read_surface,
        "service_count": getattr(st, "spine_service_count", 0),
        "mounted": getattr(st, "spine_mounted", []),
        "skipped_no_router": getattr(st, "spine_skipped_no_router", []),
        "failures": failures,
    }


_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _render_root(name: str) -> str:
    """Serve a repo-root view file (the factory/spec-canonical filenames) with
    the same Clerk-PK injection app/static pages get."""
    html = (_REPO_ROOT / name).read_text(encoding="utf-8")
    html = html.replace("__CLERK_PK__", _os.getenv("CLERK_PUBLISHABLE_KEY", ""))
    return _inject_build_badge(html)


@app.get("/perspectives", response_class=HTMLResponse)
def perspectives_page():
    """v1.1 Perspectives: deterministic faceted views + trust-diff."""
    return _render_root("perspective_tree_view.html")


@app.get("/scan", response_class=HTMLResponse)
def scan_page():
    """Killer feature: paste an mcp.json, get a provenance-cited risk report."""
    # Combination check (app/static/combination_warning.js): off unless COMBINATION_WARNING=1.
    return _render_root("scan_view.html").replace(
        "__COMBINATION_WARNING__", "1" if _combination_warning_on() else "0")


@app.get("/dispute", response_class=HTMLResponse)
def dispute_page():
    """User-facing score-dispute form (closes the dispute-UI frontend gap; backend live since 2026-06-28)."""
    return _render_root("dispute_view.html")


@app.get("/ask", response_class=HTMLResponse)
def ask_page():
    """v2 slice: grounded Ask with mandatory citations."""
    return _render_root("ask_search_view.html")


@app.get("/threat-intel", response_class=HTMLResponse)
def threat_intel_page():
    """P2 vuln/OTX/CVE surfacing: per-server advisories + threat-intel refs
    (curated vs aggregator), INSUFFICIENT when the kill-switch is off."""
    return _render_root("server_threat_intel_view.html")


@app.get("/roadmap", response_class=HTMLResponse)
def roadmap_page():
    """FATHER launch condition: the public roadmap, so v1 reads as a
    foundation, not 'just a lookup'."""
    return _render_root("roadmap_announcement.html")


@app.get("/dashboard/exemptions", response_class=HTMLResponse)
def exemptions_dashboard_page():
    """Exemptions dashboard: manage and view MCP server risk-score exemptions."""
    return _render_root("mcp_exemptions_dashboard_view.html")


@app.get("/explore")
def explore_redirect():
    """Deep-link fix (treewalk 2026-07-03 gap #7): /explore as a raw URL 404'd;
    only the client-routed /app/explore worked. Permanent redirect keeps old
    links and address-bar guesses working."""
    return RedirectResponse("/app/explore", status_code=308)


@app.get("/app", response_class=HTMLResponse)
def app_page():
    return _render("app.html", ssr_dashboard_stat=True)


@app.get("/app/{rest:path}", response_class=HTMLResponse)
def app_spa(rest: str):
    return _render("app.html")


@app.middleware("http")
async def _security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Production Clerk serves clerk-js from its own Frontend API host,
    # clerk.ai-assaymark.ai (the host the live pk_live key decodes to), which
    # neither *.clerk.com nor *.clerk.accounts.dev matches, and 'self' is the
    # exact origin only. Without it an enforced policy would block sign-in; with
    # no report-uri the report-only policy could never show that.
    # challenges.cloudflare.com is Clerk's bot-protection widget (Clerk's CSP doc).
    resp.headers["Content-Security-Policy-Report-Only"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://clerk.ai-assaymark.ai https://*.clerk.accounts.dev https://*.clerk.com https://challenges.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://clerk.ai-assaymark.ai https://*.clerk.accounts.dev https://*.clerk.com https://api.clerk.com; "
        "frame-src https://clerk.ai-assaymark.ai https://*.clerk.accounts.dev https://*.clerk.com https://challenges.cloudflare.com; "
        "worker-src 'self' blob:; base-uri 'self'; frame-ancestors 'none'; "
        "report-uri /api/csp-report"
    )
    return resp


# --- CSP violation reports ----------------------------------------------------
# A report-only CSP is only worth having if its reports land somewhere. Counts
# only, like /api/funnel: (directive, blocked host) pairs; no page URLs, no IPs,
# no raw bodies kept. Bounded: the body is read up to _CSP_REPORT_MAX bytes and
# the counter holds at most _CSP_REPORT_KEYS distinct keys. Always 204.
from collections import Counter as _Counter
from urllib.parse import urlsplit as _urlsplit
import json as _json
import re

_CSP_REPORT_MAX = 16384
_CSP_REPORT_KEYS = 256
_CSP_REPORTS: _Counter = _Counter()
_CSP_LOCK = threading.Lock()
_csp_log = logging.getLogger("csp")


_CSP_TOKEN_BAD = re.compile(r"[^A-Za-z0-9._:-]")
_CSP_OVERFLOW = ("_overflow", "")


def _csp_token(s: str, cap: int) -> str:
    """Log/count-safe token: anything outside [A-Za-z0-9._:-] (CR, LF, spaces,
    quotes, slashes ...) becomes '_', so a report can never forge a log line."""
    return _CSP_TOKEN_BAD.sub("_", s)[:cap]


def _csp_report_key(body: bytes):
    """(violated directive, blocked host) from a report-uri body, or None.
    Never raises: anything unexpected is None (the route answers 204 either way)."""
    try:
        doc = _json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):  # RecursionError: deeply nested JSON
        return None
    rep = doc.get("csp-report") if isinstance(doc, dict) else None
    if not isinstance(rep, dict):
        return None
    directive = rep.get("effective-directive") or rep.get("violated-directive")
    if not isinstance(directive, str) or not directive.split():
        return None
    blocked = rep.get("blocked-uri")
    blocked = blocked if isinstance(blocked, str) else ""
    if "://" in blocked:
        try:
            host = _urlsplit(blocked).hostname or ""
        except ValueError:  # e.g. "https://[bad" -- malformed IPv6 netloc
            return None
    else:
        host = blocked  # keywords: inline, eval, data, blob, self ...
    return _csp_token(directive.split()[0], 40), _csp_token(host, 80)


@app.post("/api/csp-report", status_code=204)
async def csp_report(request: Request):
    """Browser CSP violation report (report-uri). Counted, never stored raw."""
    try:
        if int(request.headers.get("content-length") or 0) > _CSP_REPORT_MAX:
            return None
    except ValueError:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _CSP_REPORT_MAX:
            return None
    key = _csp_report_key(bytes(body))
    if key is None:
        return None
    with _CSP_LOCK:
        if key not in _CSP_REPORTS and len(_CSP_REPORTS) >= _CSP_REPORT_KEYS - 1:
            key = _CSP_OVERFLOW  # the key set is full: count it, never drop it silently
        _CSP_REPORTS[key] += 1
        n = _CSP_REPORTS[key]
    if (n & (n - 1)) == 0:  # log the 1st, 2nd, 4th, 8th ... of each key
        _csp_log.warning("csp violation directive=%s blocked=%s count=%d", key[0], key[1], n)
    return None


# --- Vanity-domain redirects -------------------------------------------------
# Defensive/marketing domains all 301 to the canonical site. Suffix-matched so this
# only fires for these hosts -- mcplookup.app, www, *.fly.dev and health checks are
# never affected. Certs for these hosts are on the Fly app; DNS A/AAAA -> Fly.
_VANITY_SUFFIXES = (
    "mcprisky.io", "mcprisky.app", "mcpcheck.app", "mcpcheck.cloud",
    "mcpcheck.space", "mcpcheck.one", "mcpcheck.bot", "mcpcheck.wiki",
    "mcpchecker.app", "mcpchecker.cloud", "mcpchecker.wiki",
    # 2026-12-05 rebrand beyond MCP: ai-assaymark.ai is the new primary
    # (CANONICAL_HOST); .com/.io are also 301'd at the Cloudflare edge.
    "ai-assaymark.ai", "ai-assaymark.com", "ai-assaymark.io",
)
import os as _os_pivot  # env-driven canonical so a pivot is a secret change, not a code edit
# Pivot primary domain:  flyctl secrets set CANONICAL_HOST=<domain> -a mcplookup  (docs/DOMAIN_PIVOT_RUNBOOK.md)
# Default unchanged (mcplookup.app) until the secret is set.
_CANONICAL_HOST = (_os_pivot.environ.get("CANONICAL_HOST") or "mcplookup.app").strip().lower()
# All hosted domains = the vanity list + the historic primary; canonical served, the rest 301 to it.
_ALL_HOSTED_DOMAINS = _VANITY_SUFFIXES + ("mcplookup.app",)
_VANITY_SUFFIXES = tuple(d for d in _ALL_HOSTED_DOMAINS if d != _CANONICAL_HOST)


# Paths that must be SERVED on every hosted domain, never canonicalised.
# Svix does not follow redirects, and a client that does follow a 301 downgrades
# POST to GET and drops the body and the `svix-*` signature headers -- so a
# redirect here is a silently dropped webhook delivery, not a canonicalisation.
# `mcplookup.app` is the HISTORIC PRIMARY and therefore the most likely host on
# the Clerk endpoint record, which was created while it was canonical.
# Measured 2026-09-13: POST https://mcplookup.app/webhooks/clerk -> 301, while
# the canonical host answers an unsigned POST with 401 (verifier armed, healthy).
# That is a complete mechanism for FU-245's 78-day zero-delivery drought. It is
# NOT a diagnosis: the URL Clerk is actually configured with is still unreadable
# from anywhere we can reach. This makes the endpoint work on ANY hosted domain,
# so it is a cure that does not depend on knowing which one is registered.
_NEVER_REDIRECT_PREFIXES = ("/webhooks/",)


def _is_browser_navigation(request) -> bool:
    """Only a person's page load is canonicalised (AssayMark cutover, 2026-12-05).

    The software factory, probes, API-key customers and MCP clients call the old
    hosts with urllib / requests / curl / PowerShell. A redirect breaks them in
    ways that are silent: urllib will not follow a 308 on POST, requests drops the
    Authorization header on a cross-host redirect (-> 401 on /api/admin/*), curl
    without -L stops at the 301, and many MCP clients follow nothing. Those clients
    never ask for text/html, so they are SERVED on every hosted domain -- the same
    app, the same auth -- and the cutover cannot break them. Browsers and crawlers
    send `Accept: text/html` on a navigation and still get the 301 (SEO and the
    address bar move to the canonical host).
    """
    if request.method not in ("GET", "HEAD"):
        return False
    return "text/html" in (request.headers.get("accept") or "").lower()


@app.middleware("http")
async def _vanity_redirect(request, call_next):
    host = (request.headers.get("host") or "").split(":")[0].lower()
    path = request.url.path
    if (host and host != _CANONICAL_HOST and host.endswith(_VANITY_SUFFIXES)
            and not path.startswith(_NEVER_REDIRECT_PREFIXES)
            and _is_browser_navigation(request)):
        target = f"https://{_CANONICAL_HOST}{path}"
        if request.url.query:
            target += "?" + request.url.query
        # GET/HEAD keep 301 -- unchanged behaviour, no canonicalisation risk.
        # Everything else gets 308, which preserves method and body; 301 lets a
        # client rewrite the method to GET and swallow the request.
        code = 301 if request.method in ("GET", "HEAD") else 308
        return RedirectResponse(target, status_code=code)
    return await call_next(request)


# --- Traffic baseline (launch plan Phase 0, 2026-12-05) ----------------------
# Registered LAST so it is the OUTERMOST middleware: it counts vanity 301s and
# errors exactly as the client saw them. Counts only (class / path bucket /
# status class / referrer host); no IPs, no query strings. See app/traffic.py.
from .traffic import COUNTER as _TRAFFIC, traffic_middleware as _traffic_middleware

app.middleware("http")(_traffic_middleware)


# The real beacon body is {"event":"<name>"} -- under 40 bytes. Like
# /api/csp-report, the body is read under a hard cap and never handed to the
# framework's unbounded JSON parse: this route is unauthenticated and the VM has
# under 1 GB, so an uncapped body was a one-request worker OOM.
_FUNNEL_MAX = 1024


@app.post("/api/funnel", status_code=204)
async def funnel_event(request: Request):
    """Anonymous landing-funnel beacon. Unknown event names, malformed and
    oversized bodies are all ignored (204 either way)."""
    try:
        if int(request.headers.get("content-length") or 0) > _FUNNEL_MAX:
            return None
    except ValueError:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _FUNNEL_MAX:
            return None
    try:
        doc = _json.loads(bytes(body).decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return None
    event = doc.get("event", "") if isinstance(doc, dict) else ""
    _TRAFFIC.record_funnel(str(event)[:40], request.headers.get("user-agent") or "")
    return None


# --- Self-test ---------------------------------------------------------------
if __name__ == "__main__":
    import ast, pathlib as _p

    src = _p.Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)

    # 1. Verify attestation_refresher import is present
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")

    has_att_ref = any("attestation_refresher" in imp for imp in imports)
    assert has_att_ref, "attestation_refresher import not found in main.py"

    # 2. Verify attestation_refresher.run() call is present
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                if (isinstance(node.func.value, ast.Name) and
                        node.func.value.id == "attestation_refresher" and
                        node.func.attr == "run"):
                    calls.append("attestation_refresher.run()")

    assert calls, "attestation_refresher.run() call not found in main.py"

    # 3. Verify idempotency marker
    assert "# idempotency: attestation_refresher_wired v1" in src, (
        "idempotency marker not found"
    )

    print("PASS")
