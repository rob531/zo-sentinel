"""Traffic baseline: who actually reaches the app (launch-plan Phase 0, 2026-12-05).

Why: on 2026-12-05 the edge saw ~26k requests/week, yet the app keeps no access
log, so we could not tell a human visitor from a crawler, a scanner or an AI
assistant. The launch plan needs one trusted number -- weekly human visits --
before anything is announced.

What it records, per worker, per UTC day (bounded cardinality, no IPs, no query
strings, no user ids):
  by      "<class>|<bucket>|<status class>" -> count
  ref     external referrer host -> count (top hosts only)
  host    served host -> count (known hosted domains only, else "other")
  funnel  landing funnel event -> count (POST /api/funnel, whitelisted names)
  embed   site that showed one of our badges -> count (the badge request's referrer host, or
          "github-camo" for a badge in a GitHub README, which GitHub fetches without a referrer).
          Only a browser or GitHub's image proxy counts: a crawler that sends a referrer is not
          a page showing the badge to a reader.
  funnel_bot  funnel events sent by software that names itself a bot or headless browser,
          kept apart so they never read as visitors
  badge_ids  server ids whose badge an outside site showed (capped per worker and day)
  mcp     MCP endpoint use: "client|<name>" per initialize, "tool|<name>" per tool call. The
          client name is the software's own name from the handshake, never a person or an address.
          Calls from our own jobs are kept apart as "own|<tool>" and are never in "tool|". Each
          outside tool call is also counted once as "src|<source>": "space" (our lookup page on
          Hugging Face, used by a visitor), "browser" (another web page) or "client" (software).
  note    whitelisted operational counts, e.g. requests the per-network limit refused or
          would have refused

Counts are flushed every few minutes to `app_stats` under
`traffic:<YYYY-MM-DD>:<worker>`, overwriting that worker's cumulative row, so
several machines and gunicorn workers never contend on one row. Sum the rows
for a day to get the total (tools/traffic_report.py).

Best-effort throughout: a classification or flush failure is logged and
swallowed, never turned into a failed request.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit

log = logging.getLogger("traffic")

FLUSH_EVERY_SECS = 300.0
MAX_REF_HOSTS = 50
MAX_BADGE_IDS = 500
MAX_MCP_KEYS = 60  # per kind (client|, tool|, own|, src|), not per row (r11-263)
_CAMO_RE = re.compile(r"github-camo", re.I)
_CLIENT_NAME_RE = re.compile(r"[^A-Za-z0-9._ /@-]+")


def embedder(user_agent: str | None, ref_host: str | None) -> str | None:
    """Who showed the badge: an outside page (its host), or a GitHub README (GitHub's image proxy
    fetches those and sends no referrer). None for a direct visit, our own pages, or a crawler:
    crawlers made nearly all badge requests in December 2026 and some send a referrer."""
    if _CAMO_RE.search(user_agent or ""):
        return ref_host or "github-camo"
    if ref_host and classify(user_agent) == "human":
        return ref_host
    return None


# Our own scheduled checks say who they are in the User-Agent. Their lookups are not take-up.
_OWN_RE = re.compile(r"registry-tier-drift-guard|agent-signal-watch|tower-health-ledger|"
                     r"assaymark-(?:own|internal|monitor|probe)|"
                     r"zo-(?:slo|health|accept|outside|sentinel)", re.I)
MCP_SOURCES = {"space", "browser", "client"}
NOTES = {"netlimit_would", "netlimit_refused", "pagelimit_would", "pagelimit_refused"}


def is_own(user_agent: str | None) -> bool:
    return bool(_OWN_RE.search(user_agent or ""))


def badge_id(path: str) -> str | None:
    sid = (path or "").split("/badge/", 1)[-1] if "/badge/" in (path or "") else ""
    sid = sid[:-4] if sid.endswith(".svg") else sid
    return sid[:128] or None

# AI assistants and AI-training crawlers, reported apart from search bots: being
# cited by assistants is a launch channel in its own right.
_AI_RE = re.compile(
    r"gptbot|chatgpt-user|oai-searchbot|claudebot|claude-web|claude-user|anthropic-ai|"
    r"perplexitybot|perplexity-user|google-extended|ccbot|bytespider|applebot-extended|"
    r"meta-externalagent|cohere-ai|amazonbot|youbot|diffbot",
    re.I,
)
_SEARCH_RE = re.compile(r"googlebot|bingbot|duckduckbot|yandex|baiduspider|applebot|slurp", re.I)
_BOT_RE = re.compile(
    r"bot\b|bot/|crawl|spider|scan|curl|wget|python|httpx|aiohttp|go-http|java/|okhttp|axios|"
    r"node-fetch|undici|libwww|headless|phantom|zgrab|masscan|nmap|nuclei|preview|monitor|"
    r"uptime|feedfetcher|facebookexternalhit|semrush|ahrefs|mj12|dotbot|petalbot|censys|"
    r"expanse|fly-|healthcheck",
    re.I,
)

# Top-level path segments worth telling apart. Anything else is "other", so a
# scanner probing ten thousand paths cannot blow up the row.
_BUCKETS = {
    "", "app", "api", "static", "webhooks", "health", "disclaimer", "ask", "scan",
    "perspectives", "roadmap", "threat-intel", "dispute", "explore", "dashboard",
    "s", "server", "badge", "robots.txt", "sitemap.xml", "llms.txt", ".well-known",
    "favicon.ico", "spine", "auth", "rbac", "evidence", "disputes", "usage",
}

KNOWN_HOSTS = {
    "ai-assaymark.ai", "www.ai-assaymark.ai", "ai-assaymark.com", "ai-assaymark.io",
    "mcprisky.io", "www.mcprisky.io", "mcplookup.app", "www.mcplookup.app",
    "mcplookup.fly.dev",
}

FUNNEL_EVENTS = {
    "landing_view", "notice_ack", "signin_start", "signup_done", "first_lookup",
    "server_page_view", "badge_click",
}


def classify(user_agent: str | None) -> str:
    ua = (user_agent or "").strip()
    if not ua:
        return "empty"
    if _AI_RE.search(ua):
        return "ai"
    if _SEARCH_RE.search(ua):
        return "search"
    if _BOT_RE.search(ua):
        return "bot"
    if not ua.lower().startswith("mozilla/"):
        return "bot"  # real browsers all still send the Mozilla/ prefix
    return "human"


def bucket(path: str) -> str:
    seg = (path or "/").lstrip("/").split("/", 1)[0].lower()
    return ("/" + seg) if seg in _BUCKETS else "other"


def status_class(code: int) -> str:
    return f"{int(code) // 100}xx" if 100 <= int(code) <= 599 else "other"


def referrer_host(referer: str | None, served_host: str) -> str | None:
    if not referer:
        return None
    try:
        h = (urlsplit(referer).hostname or "").lower()
    except ValueError:
        return None
    if not h or h == served_host or h in KNOWN_HOSTS:
        return None  # internal navigation is not a source
    return h[:80]


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# When this process started. A restarted machine hands out the same process ids again, so
# without it a new worker took over the old worker's row for the day and overwrote its counts:
# on 2026-12-24 two releases left the day's rows with about a third of the requests served.
_BOOT = format(int(time.time()), "x")


def _worker_id() -> str:
    m = os.environ.get("FLY_MACHINE_ID") or socket.gethostname()
    return f"{m}:{os.getpid()}:{_BOOT}"


class TrafficCounter:
    def __init__(self, flush_every: float = FLUSH_EVERY_SECS, sink=None):
        self._lock = threading.Lock()
        self._day = _today()
        self._by: Counter = Counter()
        self._ref: Counter = Counter()
        self._host: Counter = Counter()
        self._funnel: Counter = Counter()
        self._embed: Counter = Counter()
        self._badge_ids: set = set()
        self._mcp: Counter = Counter()
        self._funnel_bot: Counter = Counter()
        self._note: Counter = Counter()
        self._flush_every = flush_every
        self._last_flush = time.monotonic()
        self._flushing = False
        self._sink = sink or _write_app_stats

    # -- recording ---------------------------------------------------------
    def _roll_day(self) -> dict | None:
        """On UTC day change, hand back the finished day's snapshot and reset."""
        today = _today()
        if today == self._day:
            return None
        done = self._snapshot_locked()
        self._day = today
        self._by.clear(); self._ref.clear(); self._host.clear(); self._funnel.clear()
        self._embed.clear(); self._badge_ids.clear(); self._mcp.clear()
        self._funnel_bot.clear(); self._note.clear()
        return done

    def record(self, *, path: str, status: int, user_agent: str | None,
               referer: str | None, host: str) -> None:
        cls = classify(user_agent)
        key = f"{cls}|{bucket(path)}|{status_class(status)}"
        host = (host or "").split(":")[0].lower()
        ref = referrer_host(referer, host)
        with self._lock:
            finished = self._roll_day()
            self._by[key] += 1
            self._host[host if host in KNOWN_HOSTS else "other"] += 1
            if ref and (ref in self._ref or len(self._ref) < MAX_REF_HOSTS):
                self._ref[ref] += 1
            if key.endswith("|/badge|2xx"):
                who = embedder(user_agent, ref)
                if who and (who in self._embed or len(self._embed) < MAX_REF_HOSTS):
                    self._embed[who] += 1
                sid = badge_id(path) if who else None
                if sid and len(self._badge_ids) < MAX_BADGE_IDS:
                    self._badge_ids.add(sid)
        if finished:
            self._flush_async(finished)
        self.maybe_flush()

    def record_funnel(self, event: str, user_agent: str | None = None) -> bool:
        """user_agent, when given, sends an event from self-declared automation to funnel_bot."""
        if event not in FUNNEL_EVENTS:
            return False
        bot = user_agent is not None and classify(user_agent) != "human"
        with self._lock:
            finished = self._roll_day()
            (self._funnel_bot if bot else self._funnel)[event] += 1
        if finished:
            self._flush_async(finished)
        return True

    def record_mcp(self, kind: str, name) -> bool:
        """kind is "client" (one per initialize), "tool" (one per outside tool call), "own" (one
        per tool call from our own jobs) or "src" (where an outside tool call came from)."""
        if kind not in ("client", "tool", "own", "src"):
            return False
        if kind == "src" and name not in MCP_SOURCES:
            return False
        clean = _CLIENT_NAME_RE.sub("", str(name or ""))[:40].strip() or "unnamed"
        key = f"{kind}|{clean}"
        with self._lock:
            finished = self._roll_day()
            # The cap is per kind (r11-263). Client names come from the caller's clientInfo, so
            # with one shared cap 60 outside names filled the row (prod 2026-12-26: 61 keys on
            # both workers) and our own src|/tool|/own| counters fell into "<kind>|other", where
            # usage_summary drops src|other from mcp_tool_calls_by_source.
            if key not in self._mcp and sum(
                    1 for k in self._mcp if k.startswith(kind + "|")) >= MAX_MCP_KEYS:
                key = f"{kind}|other"
            self._mcp[key] += 1
        if finished:
            self._flush_async(finished)
        return True

    def record_note(self, name: str) -> bool:
        if name not in NOTES:
            return False
        with self._lock:
            finished = self._roll_day()
            self._note[name] += 1
        if finished:
            self._flush_async(finished)
        return True

    # -- flushing ----------------------------------------------------------
    def _snapshot_locked(self) -> dict:
        return {
            "day": self._day, "worker": _worker_id(),
            "by": dict(self._by), "ref": dict(self._ref),
            "host": dict(self._host), "funnel": dict(self._funnel),
            "embed": dict(self._embed), "badge_ids": sorted(self._badge_ids),
            "mcp": dict(self._mcp), "funnel_bot": dict(self._funnel_bot),
            "note": dict(self._note),
        }

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot_locked()

    def maybe_flush(self) -> None:
        now = time.monotonic()
        if self._flushing or (now - self._last_flush) < self._flush_every:
            return
        self._last_flush = now
        self._flush_async(self.snapshot())

    def _flush_async(self, snap: dict) -> None:
        self._flushing = True

        def run():
            try:
                self._sink(snap)
            except Exception:  # noqa: BLE001 -- telemetry must never break serving
                log.debug("traffic flush failed", exc_info=True)
            finally:
                self._flushing = False

        threading.Thread(target=run, daemon=True).start()


def usage_summary(snaps) -> dict:
    """Take-up over a set of per-worker day rows (the values written to app_stats): badges shown
    on outside sites, and software calling the MCP endpoint. Counts only, no names."""
    sites, ids, clients, calls, inits, days = set(), set(), set(), 0, 0, set()
    own, src = 0, Counter()
    for v in snaps:
        v = v if isinstance(v, dict) else json.loads(v)
        days.add(v.get("day"))
        sites |= set(v.get("embed") or {})
        ids |= set(v.get("badge_ids") or [])
        for k, n in (v.get("mcp") or {}).items():
            kind, _, name = k.partition("|")
            if kind == "client":
                inits += int(n)
                if name not in ("unnamed", "other"):
                    clients.add(name)
            elif kind == "tool":
                calls += int(n)
            elif kind == "own":
                own += int(n)
            elif kind == "src" and name in MCP_SOURCES:
                src[name] += int(n)
    # mcp_tool_calls never includes our own jobs' calls; those are reported beside it.
    return {"days_with_data": len(days - {None}), "badge_embedding_sites": len(sites),
            "badges_embedded": len(ids), "mcp_client_kinds": len(clients),
            "mcp_sessions": inits, "mcp_tool_calls": calls,
            "mcp_tool_calls_by_source": {k: src.get(k, 0) for k in sorted(MCP_SOURCES)},
            "own_job_tool_calls": own}


def read_usage(days: int = 7) -> dict:
    """usage_summary over the last `days` days of app_stats rows. Read-only, one bounded query."""
    from sqlalchemy import text

    from .db import SessionLocal

    since = datetime.now(timezone.utc).date().toordinal() - max(1, min(int(days), 90)) + 1
    keys = [f"traffic:{datetime.fromordinal(since + i).strftime('%Y-%m-%d')}:%" for i in range(max(1, min(int(days), 90)))]
    out = []
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('statement_timeout', '3000', true)"))
        for k in keys:
            out += [r[0] for r in db.execute(
                text("SELECT value FROM app_stats WHERE key LIKE :k LIMIT 200"), {"k": k}).all()]
    return {"days": len(keys), **usage_summary(out)}


def _write_app_stats(snap: dict) -> None:
    from sqlalchemy import text

    from .db import SessionLocal

    key = f"traffic:{snap['day']}:{snap['worker']}"
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('statement_timeout', '3000', true)"))
            db.execute(
                text("INSERT INTO app_stats(key, value, updated_at) "
                     "VALUES (:k, CAST(:v AS jsonb), now()) "
                     "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
                {"k": key, "v": json.dumps(snap)},
            )
        else:
            db.execute(
                text("INSERT INTO app_stats(key, value, updated_at) "
                     "VALUES (:k, :v, CURRENT_TIMESTAMP) "
                     "ON CONFLICT (key) DO UPDATE SET value = excluded.value, "
                     "updated_at = CURRENT_TIMESTAMP"),
                {"k": key, "v": json.dumps(snap)},
            )
        db.commit()


COUNTER = TrafficCounter()


async def traffic_middleware(request, call_next):
    """Outermost middleware: sees redirects and errors as the client did."""
    status = 500
    try:
        resp = await call_next(request)
        status = resp.status_code
        return resp
    finally:
        try:
            h = request.headers
            COUNTER.record(path=request.url.path, status=status,
                           user_agent=h.get("user-agent"), referer=h.get("referer"),
                           host=h.get("host") or "")
        except Exception:  # noqa: BLE001
            log.debug("traffic record failed", exc_info=True)
