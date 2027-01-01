"""AssayMark MCP server: a public, read-only lookup tool for agents (launch Phase 1).

Streamable-HTTP MCP, stateless, JSON responses only (no SSE, no sessions), so it
needs no new dependency. One POST /mcp carries one JSON-RPC message.

Tools
  search_servers(query, limit)  find agent protocol servers by name, domain or URL
  get_assessment(server_id)     the published assessment, same rules as /s/{id}

Every tool result carries the heuristics disclaimer (Robin, 2026-12-05) and a link
to the server's page and dispute form. The agent-payments pool is held back exactly
as on the public pages, and verdict labels are never returned.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from . import answer_envelope
from . import public_pages as P
from .brand import brand

log = logging.getLogger(__name__)
router = APIRouter()

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_VERSION = "1.0.0"

TOOLS = [
    {
        "name": "search_servers",
        "title": "Search assessed servers",
        "description": ("Find agent protocol servers (MCP, A2A, x402 and more) that AssayMark has "
                        "assessed, by name fragment, domain, or repository/package/endpoint URL. Returns ids to "
                        "pass to get_assessment."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 2, "maxLength": 200,
                          "description": ("Name fragment (e.g. 'filesystem'), a domain (e.g. 'example.com', "
                                          "which also finds its subdomains), or a URL.")},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_assessment",
        "title": "Get a server's assessment",
        "description": ("Get AssayMark's automated, evidence-weighed risk estimate for one server "
                        "across seven axes, with when it was last assessed. Check a server before "
                        "connecting an agent to it. Results are heuristic estimations, not "
                        "statements of fact or security advice."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "server_id": {"type": "string", "minLength": 1, "maxLength": 128},
                "version": {"type": "string", "maxLength": 64,
                            "description": ("Optional. One exact release of the package the listing links "
                                            "to (for example '1.2.3'), to add what public advisories say "
                                            "about that release. Not a range or a tag.")},
            },
            "required": ["server_id"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]


def _rpc_result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _rpc_error(mid, code: int, message: str):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _tool_text(text: str, data: Optional[dict] = None, is_error: bool = False) -> dict:
    out: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if data is not None:
        out["structuredContent"] = data
    return out


def _axes(view: dict) -> dict:
    return {P.AXIS_TITLES[a]: (P._axis_evidence.phrase(a, view.get("axis_evidence"))
                               or P.label_phrase(a, view["axes"][a]))
            for a in P.AXES if a in view["axes"]}


def assessment_payload(view: dict) -> dict:
    o = P._origin()
    sid = view["server_id"]
    base = {"server_id": sid, "name": view["name"], "source": view["source"], "url": view["url"],
            "page": f"{o}/s/{sid}", "dispute": f"{o}/dispute?server_id={sid}",
            "disclaimer": P.DISCLAIMER}
    if view["held_back"]:
        base.update(status="under_recalibration", tier=None, axes={},
                    note="Agent-payments servers (x402, AP2, UCP) are being re-scored; labels hidden.")
    elif view["status"] == "unrated":
        ev = P._rating.public_evidence(view["rating_evidence"], P.AXIS_TITLES)
        base.update(status="unrated", tier=None, axes=_axes(view), rating_evidence=ev,
                    note=f"{P._rating.LABEL}: {ev['summary']}. {P._rating.KEY}",
                    assessed_at=(view["scored_at"].isoformat() if view["scored_at"] else None))
    elif view["status"] != "scored":
        base.update(status="unassessed", tier=None, axes={},
                    note=P.unassayed_sentence())
    else:
        base.update(
            status="assessed", tier=view["tier"],
            summary=P.tier_phrase(view),
            evidence=(round(view["evidence"], 2) if view["evidence"] is not None else None),
            # Same number under its right name. `evidence` stays for clients that already read it.
            model_certainty=(round(view["evidence"], 2) if view["evidence"] is not None else None),
            model_certainty_note=P.CERTAINTY_NOTE,
            axes=_axes(view),
            assessed_at=(view["scored_at"].isoformat() if view["scored_at"] else None),
            stale=not view.get("unscored") and P._is_stale(view["scored_at"]),
            # True only for an exact organisation or own-host match, never for the model's estimate of
            # the maintainer. label_capped says whether the label was actually lowered, and from what.
            official_publisher_cap=bool(view["trusted_cap"] and view.get("cap_basis") == "publisher"),
            label_capped=bool(view.get("cap_lowered")),
            cap_basis=(view.get("cap_basis") if view.get("cap_lowered") else None),
            cap_note=(P.cap_note(view) or None),
        )
        if view.get("publisher_links"):
            base["publisher_links"] = view["publisher_links"]
        if view.get("rating_evidence"):
            base["rating_evidence"] = P._rating.public_evidence(view["rating_evidence"], P.AXIS_TITLES)
        if view.get("axis_evidence"):
            base["axis_sources"] = {P.AXIS_TITLES[a]: e for a, e in view["axis_evidence"].items()
                                    if a in P.AXIS_TITLES}
        if view.get("report"):
            base.update(note=P.report_note(view), report=dict(view["report"]))
        if P.decision_note(view):
            base.update(decision_note=P.decision_note(view), capped_decision=dict(view["capped_decision"]))
        if view.get("hybrid"):
            base.update(scoring_method="hybrid_model_plus_review", note=P.HYBRID_NOTE)
    if base["status"] in ("assessed", "unrated"):
        # Dated pair beside assessed_at/stale (which stay for clients that read them). valid_until is the
        # day the page's own staleness rule starts to apply; it adds no new promise.
        base.update(answer_envelope.dated(view["scored_at"], lifetime_days=P.STALE_DAYS,
                                          now=datetime.now(timezone.utc)))
    basis = P.axis_basis(view)      # {} unless LABEL_BASIS=1
    if basis:
        base["axis_basis"] = {P.AXIS_TITLES[a]: b for a, b in basis.items() if a in P.AXIS_TITLES}
    if view.get("publisher_binding") and not view.get("report"):
        base["publisher_binding"] = view["publisher_binding"]
    purpose = P._stated_purpose(sid, view["name"], view.get("description"))
    if purpose:
        base["stated_purpose"] = purpose
    return base


def _one_line(value) -> str:
    """Listing text for a text answer: whitespace runs become one space, and control, format and
    other unprintable characters (Unicode C*) are left out. structuredContent keeps the stored text."""
    kept = (" " if c.isspace() else c for c in str(value or "")
            if c.isspace() or not unicodedata.category(c).startswith("C"))
    return " ".join("".join(kept).split())


def _assessment_text(p: dict) -> str:
    lines = [f"{_one_line(p['name']) or p['server_id']} ({p['server_id']})"]
    if p["status"] == "assessed":
        ev = f", model certainty {p['model_certainty']:.2f}" if p.get("model_certainty") is not None else ""
        lines.append(f"{p['tier']}: {p['summary']}{ev}")
        if p.get("report"):
            lines.append(f"{p['note']} Report: {p['report']['url']}")
        if p.get("decision_note"):
            lines.append(f"{p['decision_note']} File: {p['capped_decision']['url']}")
        lines += [f"- {k}: {v}" for k, v in p["axes"].items()]
        lines.append(f"Last assessed {p.get('assessed_at') or 'unknown'}"
                     + (" (may be out of date)" if p.get("stale") else ""))
    else:
        lines.append(p.get("note", ""))
        for k, why in (p.get("rating_evidence") or {}).get("not_checked", {}).items():
            lines.append(f"- {k} not checked: {why}")
    if p.get("stated_purpose"):
        sp = p["stated_purpose"]
        lines.append(f"{sp['label']} (its {sp['quoted_from']} says \"{sp['quote']}\"). {sp['note']}")
    if p.get("publisher_links"):
        pl = p["publisher_links"]
        lines.append(f"From the publisher ({pl['publisher']}): "
                     + "; ".join(f"{l['label']} {l['url']}" for l in pl["links"]) + f". {pl['note']}")
    if p.get("publisher_binding"):
        lines.append(f"Address checked: {p['publisher_binding']['summary']} {p['publisher_binding']['note']}")
    if p.get("in_date") and p.get("valid_until"):
        lines.append(f"Treat as out of date after {p['valid_until'][:10]}.")
    if p.get("version_assessment"):
        lines.append("For the version asked about: " + p["version_assessment"]["text"])
    lines += [f"Page: {p['page']}", f"Dispute: {p['dispute']}", f"Notice: {p['disclaimer']}"]
    return "\n".join(lines)


# --- Load guards (2026-12-07): the production DB is a small Fly Postgres. ----------
class _TTLCache:
    """Small in-memory result cache; repeat and no-match searches skip the DB."""

    def __init__(self, ttl: float = 300.0, size: int = 2000):
        self.ttl, self.size = ttl, size
        self._d: dict = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._d.get(key)
            if hit is None or time.monotonic() - hit[0] > self.ttl:
                return None
            return hit[1]

    def put(self, key, value) -> None:
        with self._lock:
            if len(self._d) >= self.size:
                self._d.clear()
            self._d[key] = (time.monotonic(), value)


_SEARCH_CACHE = _TTLCache()


# 2026-12-09: the name scan returns the first rows it meets, and most registry rows
# are unassessed, so a lookup for "notion" or "postgres" showed five Unassayed cards
# while assessed servers with the same name existed. Read a bounded candidate set
# (the same single LIMITed scan, just a larger LIMIT) and rank in Python: exact URL
# first, then servers with a published tier, then the rest. No ORDER BY in SQL, which
# would force a full-table sort and run into the statement timeout.
SEARCH_CANDIDATES = 50


# 2026-12-10, after the first fix deployed: the first 50 name matches for "notion",
# "postgres" or "filesystem" are still all unassessed (heap order clusters the newer,
# unscored registry imports), so ranking alone cannot surface assessed namesakes.
# Ask for them directly first, on its own short-timeout session: for common names it
# stops after `limit` hits; for rare ones it may time out, and then we just fall back
# to the plain scan.


def _scored_candidates(like: str, limit: int) -> list:
    from sqlalchemy import text
    try:
        with P._session() as db:
            P._arm_timeout(db, 1500)
            return [tuple(r) for r in db.execute(text(
                "SELECT server_id, name, registry_source, url, risk_tier "
                "FROM mcp_server_registry "
                "WHERE name ILIKE :l ESCAPE '\\' "
                "AND upper(risk_tier) IN ('LOW','MEDIUM','HIGH','CRITICAL') LIMIT :n"),
                {"l": like, "n": limit}).all()]
    except Exception:  # noqa: BLE001 -- timeout or DB hiccup: fall back to the plain scan
        log.info("scored-first search fell back", exc_info=True)
        return []


# 2026-12-28: "trellis.law" found nothing although a listing is served from
# https://mcp.trellis.law/..., because only the whole URL or the name was compared. A query
# shaped like a domain or URL now also matches listings on that host or a subdomain of it.
# The host match has no index, so it reads the table (~0.6 s warm). It runs only for queries
# of that shape, inside the same search slot and result cache, under its own short timeout,
# and a timeout only means the name results are returned alone.
_URL_QUERY = re.compile(r"(?:https?://)?(?:www\.)?((?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*[a-z0-9])(:\d+)?(/\S*)?", re.I)


def url_query(q: str) -> Optional[tuple]:
    """(host, port + path without a trailing slash or .git) when q is a domain or URL, else None."""
    m = _URL_QUERY.fullmatch(q.strip())
    if m is None:
        return None
    path = (m.group(2) or "") + (m.group(3) or "").rstrip("/")
    return m.group(1).lower(), path[:-4] if path.endswith(".git") else path


def _url_candidates(q: str, limit: int) -> list:
    """Listings at the address in q: the exact address first (indexed), then its host."""
    from sqlalchemy import bindparam, text
    parts = url_query(q)
    if parts is None:
        return []
    host, path = parts
    cols = "SELECT server_id, name, registry_source, url, risk_tier FROM mcp_server_registry "
    same = [f"{scheme}://{www}{host}{path}{end}" for scheme in ("https", "http")
            for www in ("", "www.") for end in ("", "/")]
    try:
        with P._session() as db:
            P._arm_timeout(db, 2500)
            rows = [tuple(r) for r in db.execute(
                text(cols + "WHERE url IN :same LIMIT :n").bindparams(bindparam("same", expanding=True)),
                {"same": same, "n": limit}).all()]
            if rows and path:
                return rows
            pattern = r"^https?://([^/?#]*\.)?" + re.escape(host + path) + (r"([/?#]|$)" if path else r"([:/?#]|$)")
            return rows + [tuple(r) for r in db.execute(
                text(cols + "WHERE url ~* :p LIMIT :n"), {"p": pattern, "n": limit}).all()]
    except Exception:  # noqa: BLE001 -- timeout or DB hiccup: the name results stand alone
        log.info("search by address fell back", exc_info=True)
        return []


def _named_candidates(q: str, limit: int) -> list:
    """Listings whose whole name is q (any case), assessed ones first. The other two name reads
    stop at their LIMIT, so on their own they can miss this row when many names contain q."""
    from sqlalchemy import text
    try:
        with P._session() as db:
            P._arm_timeout(db, 1500)
            return [tuple(r) for r in db.execute(text(
                "SELECT server_id, name, registry_source, url, risk_tier "
                "FROM mcp_server_registry "
                "WHERE name ILIKE :l ESCAPE '\\' "
                "ORDER BY CASE WHEN upper(risk_tier) IN ('LOW','MEDIUM','HIGH','CRITICAL') "
                "THEN 0 ELSE 1 END LIMIT :n"),
                {"l": _like_literal(q), "n": limit}).all()]
    except Exception:  # noqa: BLE001 -- timeout or DB hiccup: the other name reads stand alone
        log.info("search by whole name fell back", exc_info=True)
        return []


def _like_literal(q: str) -> str:
    """q as a LIKE pattern that matches only itself."""
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_named(row, q: str) -> bool:
    return str(row[1] or "").strip().lower() == q.strip().lower()


def _has_tier(risk_tier) -> bool:
    return bool(risk_tier) and str(risk_tier).strip().lower() not in ("unassessed", "unrated", "unknown", "")


def rank_search_rows(cands, q: str, at_address=frozenset(), named=frozenset()) -> list:
    """(server_id, name, source, url, risk_tier) rows -> (server_id, name, source, url),
    exact-URL match first, then listings at the searched address, then listings whose whole
    name is the query (or whose id is in `named`), then assessed, keeping scan order within
    each group."""
    ranked = sorted(enumerate(cands),
                    key=lambda ir: (ir[1][3] != q, ir[1][0] not in at_address,
                                    not (ir[1][0] in named or _is_named(ir[1], q)),
                                    not _has_tier(ir[1][4]), ir[0]))
    out, seen = [], set()
    for _, r in ranked:
        if r[0] not in seen:
            seen.add(r[0])
            out.append(tuple(r[:4]))
    return out


def collapse_to_identity(db, cands, q=None) -> list:
    """One search row per server identity: every alias listing is replaced by its
    canonical listing (fetched if the scan did not return it), keeping first-seen order."""
    from sqlalchemy import bindparam, text

    from .identity import canonical_map
    cmap = canonical_map(db, [c[0] for c in cands])
    have = {c[0]: tuple(c) for c in cands}
    missing = sorted({cmap.get(c[0], c[0]) for c in cands} - set(have))
    if missing:
        try:
            with db.begin_nested():
                for r in db.execute(text(
                        "SELECT server_id, name, registry_source, url, risk_tier "
                        "FROM mcp_server_registry WHERE server_id IN :ids")
                        .bindparams(bindparam("ids", expanding=True)), {"ids": missing}).all():
                    have[r[0]] = tuple(r)
        except Exception:  # noqa: BLE001 -- fall back to the alias row itself
            log.info("canonical row fetch failed open", exc_info=True)
    out = []
    for c in cands:
        row = have.get(cmap.get(c[0], c[0])) or tuple(c)
        if q is not None and c[3] == q and row[3] != q:
            # the searched URL is this alias's listing: keep the exact-URL rank
            row = (row[0], row[1], row[2], q, row[4])
        out.append(row)
    return out


_SEARCH_SLOTS = threading.BoundedSemaphore(2)   # concurrent name scans per worker
MAX_BATCH_CALLS = 5                              # tools/call messages per POST


def call_tool(name: str, args: dict) -> dict:
    from sqlalchemy import text

    if name == "get_assessment":
        sid = str(args.get("server_id", "")).strip()
        if not P._SAFE_ID.match(sid):
            return _tool_text("server_id is not valid.", is_error=True)
        from .identity import canonical_of
        with P._session() as db:
            P._arm_timeout(db, 4000)
            canon = canonical_of(db, sid)
            view = P.load_public_view(db, canon)
            if view is not None and args.get("version") is not None:
                P.package_first(view, sid)
        if view is None:
            return _tool_text(f"No server with id {sid}. Use search_servers first.", is_error=True)
        p = assessment_payload(view)
        if canon != sid:
            # Another listing of the same server: answer with the server's one assessment.
            p["requested_server_id"] = sid
            p["note_identity"] = ("This id is another directory listing of the same server; "
                                  "the assessment shown is the server's single assessment.")
        if args.get("version") is not None:
            # Honoured only when VERSION_RATINGS=1 (fly.toml). Switching that off again should
            # also take the argument out of the TOOLS literal above.
            from . import version_lookup
            va = version_lookup.answer(view, args.get("version"))   # None unless VERSION_RATINGS=1
            if va is not None:
                p["version_assessment"] = va
        return _tool_text(_assessment_text(p), p)

    if name == "search_servers":
        q = str(args.get("query", "")).strip()[:200]
        try:
            limit = max(1, min(10, int(args.get("limit", 5))))
        except (TypeError, ValueError):
            limit = 5
        if len(q) < 2:
            return _tool_text("query must be at least 2 characters.", is_error=True)
        key = (q.lower(), limit)
        rows = _SEARCH_CACHE.get(key)
        if rows is None:
            # A name search is a sequential scan (no trigram index); one that matches
            # nothing reads the whole table and runs into the statement timeout. Cap how
            # many run at once so lookups can never hold every DB connection.
            if not _SEARCH_SLOTS.acquire(timeout=0.5):
                return _tool_text("Search is busy; please retry in a few seconds.", is_error=True)
            try:
                like = "%" + _like_literal(q) + "%"
                at_url = _url_candidates(q, SEARCH_CANDIDATES)
                named = _named_candidates(q, SEARCH_CANDIDATES)
                scored = _scored_candidates(like, limit)
                with P._session() as db:
                    P._arm_timeout(db, 3000)
                    cands = at_url + named + scored + [tuple(r) for r in db.execute(text(
                        "SELECT server_id, name, registry_source, url, risk_tier "
                        "FROM mcp_server_registry "
                        "WHERE url = :u OR name ILIKE :l ESCAPE '\\' LIMIT :n"),
                        {"u": q, "l": like, "n": SEARCH_CANDIDATES}).all()]
                    at_name = [i for i, c in enumerate(cands) if _is_named(c, q)]
                    cands = collapse_to_identity(db, cands, q)
                # collapse_to_identity returns one row per candidate, in order.
                rows = rank_search_rows(cands, q, {c[0] for c in cands[:len(at_url)]},
                                        {cands[i][0] for i in at_name})[:limit]
            finally:
                _SEARCH_SLOTS.release()
            _SEARCH_CACHE.put(key, rows)
        o = P._origin()
        items = [{"server_id": r[0], "name": r[1], "source": r[2], "url": r[3],
                  "page": f"{o}/s/{r[0]}"} for r in rows]
        if not items:
            return _tool_text(f"No assessed servers match '{q}'.", {"results": []})
        txt = "\n".join(f"- {_one_line(i['name']) or i['server_id']} [{_one_line(i['source'])}] id={i['server_id']}"
                        for i in items)
        return _tool_text(txt + "\nCall get_assessment with an id for details.", {"results": items})

    return _tool_text(f"Unknown tool {name}.", is_error=True)


def _count(kind: str, name) -> None:
    """Usage count for the integrations measure (app/traffic.py). Never fails a call."""
    try:
        from .traffic import COUNTER
        COUNTER.record_mcp(kind, name)
    except Exception:  # noqa: BLE001
        log.debug("mcp usage count failed", exc_info=True)


def call_source(request: Request) -> str:
    """Where a call came from, for the take-up counts only: "own" (one of our scheduled checks,
    which name themselves in the User-Agent), "space" (a visitor using our lookup page on
    Hugging Face), "browser" (another web page) or "client" (software calling the endpoint)."""
    from .traffic import is_own
    h = request.headers
    if is_own(h.get("user-agent")):
        return "own"
    origin = h.get("origin") or ""
    # Our lookup page on Hugging Face calls from its own server and names itself.
    if PUBLIC_MCP_ORIGIN_RE.fullmatch(origin) or "assaymark-space" in (h.get("user-agent") or "").lower():
        return "space"
    return "browser" if origin else "client"


def handle(msg: Any, source: str = "client") -> Optional[dict]:
    """One JSON-RPC message in, one response out (None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:  # notification (e.g. notifications/initialized)
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        ver = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        if source != "own":
            _count("client", (params.get("clientInfo") or {}).get("name")
                   if isinstance(params.get("clientInfo"), dict) else None)
        return _rpc_result(mid, {
            "protocolVersion": ver,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "assaymark", "title": brand()["name"], "version": SERVER_VERSION},
            "instructions": (f"{brand()['description']} Use search_servers then get_assessment. "
                             f"{P.DISCLAIMER} Never describe a server as safe or unsafe."),
        })
    if method == "ping":
        return _rpc_result(mid, {})
    if method == "tools/list":
        return _rpc_result(mid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in {t["name"] for t in TOOLS} or not isinstance(args, dict):
            return _rpc_error(mid, -32602, f"Unknown tool or bad arguments: {name}")
        if source == "own":
            _count("own", name)
        else:
            _count("tool", name)
            _count("src", source)
        try:
            return _rpc_result(mid, call_tool(name, args))
        except Exception:  # noqa: BLE001 -- a tool failure is a tool result, not a 500
            log.warning("mcp tool %s failed", name, exc_info=True)
            return _rpc_result(mid, _tool_text("Lookup failed; please retry shortly.", is_error=True))
    return _rpc_error(mid, -32601, f"Method not found: {method}")


@router.post("/mcp", include_in_schema=False)
async def mcp_post(request: Request):
    if (r := P._limited(request)) is not None:
        return r
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400)
    source = call_source(request)
    if isinstance(body, list):  # batch (2025-03-26)
        msgs = body[:20]
        calls = sum(1 for m in msgs if isinstance(m, dict) and m.get("method") == "tools/call")
        if calls > MAX_BATCH_CALLS:
            return JSONResponse(_rpc_error(None, -32600, f"At most {MAX_BATCH_CALLS} tool calls per batch."),
                                status_code=400)
        # Every tool call in a batch costs a rate-limit slot, like a separate POST.
        for _ in range(max(0, calls - 1)):
            if not P.LIMITER.allow(P._client(request)):
                return PlainTextResponse("Too many requests. Please slow down.", status_code=429,
                                         headers={"Retry-After": "60"})
        # DB work runs off the event loop so a slow lookup never stalls the worker.
        out = [x for x in await run_in_threadpool(lambda: [handle(m, source) for m in msgs]) if x is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    res = await run_in_threadpool(handle, body, source)
    if res is None:
        return Response(status_code=202)
    return JSONResponse(res)


# --- Browser access from Hugging Face Spaces (2026-12-07) ----------------------
# The site-wide CORSMiddleware allowlist (APP_CORS_ORIGINS) rejects other origins and
# allows credentials. A static HF Space that looks servers up from the browser needs
# /mcp only, and needs no cookies. So this is path-scoped and credential-less:
#   * only the exact path /mcp;
#   * only https origins on *.hf.space / *.static.hf.space;
#   * Access-Control-Allow-Credentials is never sent (a page there cannot act as a
#     signed-in user), and every other path keeps the site-wide policy unchanged.
import re as _re  # noqa: E402

PUBLIC_MCP_ORIGIN_RE = _re.compile(r"https://[a-z0-9][a-z0-9-]{0,62}\.(?:static\.)?hf\.space")
_PUBLIC_MCP_HEADERS = "content-type, accept, mcp-protocol-version"


async def public_mcp_cors(request: Request, call_next):
    origin = request.headers.get("origin") or ""
    # fullmatch, not match: `$` in a Python regex also matches before a trailing newline.
    if request.url.path != "/mcp" or not PUBLIC_MCP_ORIGIN_RE.fullmatch(origin):
        return await call_next(request)
    if request.method == "OPTIONS":
        return Response(status_code=204, headers={
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": _PUBLIC_MCP_HEADERS,
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        })
    resp = await call_next(request)
    resp.headers["Access-Control-Allow-Origin"] = origin
    if "access-control-allow-credentials" in resp.headers:
        del resp.headers["access-control-allow-credentials"]
    vary = [v.strip() for v in (resp.headers.get("vary") or "").split(",") if v.strip()]
    if not any(v.lower() == "origin" for v in vary):
        vary.append("Origin")
    resp.headers["Vary"] = ", ".join(vary)   # append, never drop an inner Vary (e.g. Accept-Encoding)
    return resp


@router.get("/mcp", include_in_schema=False)
def mcp_get():
    # Stateless server: no server-initiated stream. Spec says 405 here.
    return Response(status_code=405, headers={"Allow": "POST"})
