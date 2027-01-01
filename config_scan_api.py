"""config_scan_api.py -- POST /api/scan: "Scan my config" (the acquisition demo).

FATHER's day-3 killer feature (2026-07-02 compressed ruling): paste an mcp.json
(Claude Desktop / mcp client config) and get a per-server risk report -- verdict
tier + the 7 axes + known vulnerabilities, each with provenance -- and an honest
UNKNOWN for servers we haven't scored. Pure demo of the whole moat in one call,
and the strongest single reason for a developer to come back. Reuses the live
registry + verdict + vuln surfaces; introduces no new claim type.

Matching a config entry to a registry server is DETERMINISTIC (vuln_identity
repo/package keys) -- never fuzzy; an entry we can't identify is reported as
UNKNOWN, not guessed at. An entry is identified by the package or repository its
launcher runs, or by the address it connects to; its key in the config is a
private label and later arguments belong to the program, so neither names it.
scan_view.html identityOf applies the same rule in the browser: change both.
"""
from __future__ import annotations

import json
import re
from typing import List, Optional, Tuple
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import served_tier
from app.rating_view import record_tier
from app.db import get_session
from app.identity import canonical_of
from app.read_surface_guard import arm_statement_timeout, is_statement_timeout
from app.models import McpLlmAxisScore, McpServerRegistry
from vuln_exposure_api import _SEV_ORDER, server_vulns
from vuln_identity import repo_key, server_identities
from verdict_breakdown_api import Principal, _latest_model_version, charge_lookup, get_principal
from server_registry_search_api import _like_literal

router = APIRouter(prefix="/api", tags=["scan"])
MAX_ENTRIES = 50
_SCAN_CANDIDATE_LIMIT = 250
_I = re.IGNORECASE | re.ASCII
# A git address or bare host/owner/repo, anchored: a repository path on another host is not it.
_GIT_REF_RX = re.compile(
    r"(?:git\+)?(?:(?:https?|ssh|git)://(?:[^/@\s?#\\]+@)?|git@)?(?:www\.)?"
    r"(github\.com|gitlab\.com|bitbucket\.org)[/:]"
    r"([a-z0-9_.-]+)/([a-z0-9_.-]+?)(?:\.git)?(?:[/?#@].*)?", _I)
_SCOPED_RX = re.compile(r"@[a-z0-9_.~-]+/[a-z0-9_.~-]+", _I)
_NPM_SPEC_RX = re.compile(
    r"(@[a-z0-9_.~-]+/[a-z0-9_.~-]+|[a-z0-9_][a-z0-9_.~-]*)(?:@[a-z0-9_.^~<>=*+-]+)?", _I)
_PYPI_SPEC_RX = re.compile(
    r"([a-z0-9][a-z0-9_.-]*)(?:\[[a-z0-9_.,-]+\])?(?:[@=~<>!][a-z0-9_.,*+=~<>!-]*)?", _I)
_PKG_PAGE_RX = re.compile(
    r"https?://(?:www\.)?(?:npmjs\.com/package/((?:@|%40)[a-z0-9_.~-]+(?:/|%2f)[a-z0-9_.~-]+|[a-z0-9_.~-]+)"
    r"|pypi\.org/project/([a-z0-9_.-]+))(?:[/?#].*)?", _I)
# Launchers that fetch a package and run it: (command, leading args) -> registry.
_LAUNCHERS = {("npx",): "npm", ("bunx",): "npm", ("pnpx",): "npm", ("pnpm", "dlx"): "npm",
              ("yarn", "dlx"): "npm", ("npm", "exec"): "npm", ("npm", "x"): "npm",
              ("bun", "x"): "npm", ("uvx",): "pypi", ("uv", "tool", "run"): "pypi",
              ("pipx", "run"): "pypi"}
_SWITCHES = {"-y", "--yes", "-q", "--quiet", "--silent", "--bun", "--no-install", "--ignore-existing",
             "--offline", "--prefer-offline", "--prefer-online", "--isolated", "--no-cache",
             "--refresh", "--verbose"}
_PACKAGE_FLAGS = {"npm": {"-p", "--package"}, "pypi": {"--from", "--spec"}}
_VALUE_FLAGS = {"npm": set(), "pypi": {"-p", "--python", "--with"}}
# Packages that only connect to the address given as their first argument.
_BRIDGES = {"mcp-remote"}


class ScanRequest(BaseModel):
    config: str            # raw mcp.json text (or any JSON with mcpServers)


def _launched(args: List[str], eco: str) -> Tuple[Optional[str], List[str]]:
    """(package spec, the program's own arguments) from a launcher's arguments. A flag we
    do not know may take a value or change what runs, so it gives (None, [])."""
    named, i = None, 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "--":
            i += 1
            break
        flag, eq, value = args[i].partition("=")
        if flag in _PACKAGE_FLAGS[eco] or flag in _VALUE_FLAGS[eco]:
            if not eq:
                i += 1
                value = args[i] if i < len(args) else ""
            if flag in _PACKAGE_FLAGS[eco]:
                if named is not None:
                    return None, []
                named = value
        elif args[i] not in _SWITCHES:
            return None, []
        i += 1
    if i >= len(args):
        return None, []
    program, rest = args[i], args[i + 1:]
    if named is None:
        return program, rest
    # "-p pkg cmd" can run any program, so the package names it only when cmd is its own name.
    git = _GIT_REF_RX.fullmatch(named)
    spec = (_NPM_SPEC_RX if eco == "npm" else _PYPI_SPEC_RX).fullmatch(named)
    own = git.group(3) if git else spec.group(1).rsplit("/", 1)[-1] if spec else None
    return (named, rest) if own and _pypi_norm(own) == _pypi_norm(program) else (None, [])


def _pypi_norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _entry_hint(spec: dict) -> Optional[str]:
    """The public identity of what an entry runs or connects to, or None."""
    command, args = spec.get("command"), spec.get("args") or []
    if not command:
        url = spec.get("url") or spec.get("serverUrl")
        if url:
            return url.strip() if isinstance(url, str) else None
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return None
    if command:
        if not isinstance(command, str):
            return None
        argv = [command] + args
        if _program(argv[0]) == "cmd" and len(argv) > 2 and argv[1].lower() == "/c":
            argv = argv[2:]
        argv[0] = _program(argv[0])
        if argv[:2] == ["go", "run"]:
            git = _GIT_REF_RX.fullmatch(argv[2]) if len(argv) > 2 else None
            return _repo_url(git) if git else None
        head = next((h for h in _LAUNCHERS if tuple(argv[:len(h)]) == h), None)
        if head is None:
            return None
        eco, args = _LAUNCHERS[head], argv[len(head):]
    else:
        eco = "npm"
    package, rest = _launched(args, eco)
    if not package:
        return None
    git = _GIT_REF_RX.fullmatch(package)
    if git:
        return _repo_url(git)
    m = (_NPM_SPEC_RX if eco == "npm" else _PYPI_SPEC_RX).fullmatch(package)
    if not m:
        return None
    name = m.group(1)
    if eco == "pypi":
        return f"https://pypi.org/project/{name}"
    if name.lower() in _BRIDGES:
        return rest[0] if rest and re.match(r"https?://", rest[0], _I) else None
    if name.startswith("@"):
        return name
    # Without a launcher a plain word is not known to be a package.
    return f"https://www.npmjs.com/package/{name}" if command else None


def _program(command: str) -> str:
    return re.sub(r"\.(?:cmd|exe|bat|ps1)$", "", re.split(r"[\\/]", command)[-1].lower())


def _repo_url(m: "re.Match[str]") -> str:
    return f"https://{m.group(1).lower()}/{m.group(2)}/{m.group(3)}"


def extract_servers(config_text: str) -> List[dict]:
    """Pull candidate servers from an mcp.json. Tolerant of the common shapes:
    {"mcpServers": {"name": {"command":..,"args":[..url..], "url":..}}}.
    Returns [{name, hint}] where hint is the url/package the entry runs, or None."""
    try:
        data = json.loads(config_text)
    except Exception:
        raise HTTPException(status_code=400, detail="config is not valid JSON")
    servers = []
    blocks = data.get("mcpServers") or data.get("servers") or {}
    if isinstance(blocks, dict):
        items = blocks.items()
    elif isinstance(blocks, list):
        items = [(b.get("name", f"server_{i}"), b) for i, b in enumerate(blocks)]
    else:
        items = []
    for name, spec in list(items)[:MAX_ENTRIES]:
        name, given = str(name), [name]
        if isinstance(spec, dict):
            args = spec.get("args")
            given += [spec.get("url"), spec.get("serverUrl"), spec.get("command")]
            given += args if isinstance(args, list) else [args]
        # A JSON "\u0000" decodes to NUL, which psycopg refuses with an unmapped
        # ValueError (HTTP 500); the URL NUL guard does not read bodies.
        if any(isinstance(v, str) and "\x00" in v for v in given):
            raise HTTPException(status_code=400,
                                detail="config must not contain a NUL (\\u0000) character")
        servers.append({"name": name, "hint": _entry_hint(spec) if isinstance(spec, dict) else None})
    return servers


def _package_ident(url: Optional[str]) -> Optional[str]:
    """pkg:npm/<name> or pkg:pypi/<name> for a package's own registry page, or None."""
    m = _PKG_PAGE_RX.fullmatch((url or "").strip())
    if not m:
        return None
    if m.group(1):
        return f"pkg:npm/{unquote(m.group(1)).lower()}"
    return f"pkg:pypi/{_pypi_norm(m.group(2))}"


def _wanted_identity(hint: Optional[str]) -> Optional[str]:
    """The one canonical identity key a hint stands for, or None."""
    hint = (hint or "").strip()
    git = _GIT_REF_RX.fullmatch(hint)
    if git:
        return repo_key(_repo_url(git))
    if _SCOPED_RX.fullmatch(hint):
        return f"pkg:npm/{hint.lower()}"
    return _package_ident(hint)


def _candidate_clauses(ident: str) -> list:
    """SQL conditions that narrow the registry to rows that may carry `ident`, so
    Postgres does the narrowing before the exact check, not a 600k-row read here.

    The text comes from the caller's config: escape % _ and \\ so it narrows on its own
    text, not as a pattern that can fill the candidate limit with non-matches and crowd
    the true server out. Package patterns end where the name ends for the same reason."""
    url, name = McpServerRegistry.url, McpServerRegistry.name
    if ident.startswith("repo:"):
        pat = f"%{_like_literal(ident.split('/', 1)[1])}%"
        return [url.ilike(pat, escape="\\"), name.ilike(pat, escape="\\")]
    eco, pkg = ident[len("pkg:"):].split("/", 1)
    if eco == "npm":
        pages = ["npmjs.com/package/" + _like_literal(p) for p in {pkg, quote(pkg, safe="")}]
    else:       # "_" stands for whichever separator the page address uses
        pages = ["pypi.org/project/" + pkg.replace("-", "_")]
    clauses = [url.ilike(f"%{p}{end}", escape="\\") for p in pages for end in ("", "/%", "?%", "#%")]
    named = name.ilike(_like_literal(pkg), escape="\\")
    # A plain package name is also a common title; it counts only with package metadata.
    clauses.append(named if pkg.startswith("@") else
                   and_(named, McpServerRegistry.meta.ilike('%"package"%')))
    return clauses


def _resolve_registry_server(db: Session, hint: Optional[str]) -> Optional[McpServerRegistry]:
    """Deterministic identity resolution: candidate prefilter + exact repo/package
    key match. None => UNKNOWN."""
    wanted = _wanted_identity(hint)
    if not wanted:
        return None
    candidates = db.execute(
        select(McpServerRegistry)
        .where(or_(*_candidate_clauses(wanted)))
        .limit(_SCAN_CANDIDATE_LIMIT)
    ).scalars().all()
    for srv in candidates:
        meta = None
        if srv.meta and isinstance(srv.meta, str) and srv.meta.startswith("{"):
            try:
                meta = json.loads(srv.meta)
            except Exception:
                meta = None
        if wanted in server_identities(srv.url, srv.name, meta=meta) or \
                wanted == _package_ident(srv.url):
            return srv
        # A scoped name is an npm package name wherever a directory lists it.
        if wanted.startswith("pkg:npm/@") and \
                (srv.name or "").strip().lower() == wanted[len("pkg:npm/"):]:
            return srv
    return None


def scan_config(db: Session, config_text: str) -> dict:
    entries = extract_servers(config_text)
    results = []
    summary = {"scanned": len(entries), "identified": 0, "unknown": 0,
               "with_vulns": 0, "worst_tier": None}
    tier_rank = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
    for e in entries:
        srv = _resolve_registry_server(db, e["hint"])
        if srv is None:
            summary["unknown"] += 1
            results.append({"name": e["name"], "hint": e["hint"],
                            "status": "unknown",
                            "note": "not found in the scored registry"})
            continue
        summary["identified"] += 1
        # r11-226: one server, one assessment. The candidate match above takes the first
        # listing whose identity keys match, with no order, so a repo listed by several
        # directories resolved to an arbitrary listing -- often an alias row with its own
        # never-scored or stale registry tier. Answer with the canonical's assessment, as
        # /s/{alias} (301), the badge and the MCP get_assessment tool do (app/identity.py).
        # Fails open to the matched row (identity off, table missing, canonical gone).
        matched_id = srv.server_id
        canon = canonical_of(db, matched_id)
        if canon != matched_id:
            canon_row = db.get(McpServerRegistry, canon)
            if canon_row is not None:
                srv = canon_row
        # The axes come from the model version this server is SERVED under (the public
        # page's rule, verdict_breakdown_api._latest_model_version), not the one newest
        # model version across the whole table: on prod 2026-12-26 that global pick
        # (v3.4) was the served model for only 34 of 200 scored servers, so the scan
        # showed most servers with no axes or another model's stale ones.
        mv = _latest_model_version(db, srv.server_id)
        axes = {}
        if mv:
            for a in db.execute(select(McpLlmAxisScore).where(
                    McpLlmAxisScore.server_id == srv.server_id,
                    McpLlmAxisScore.model_version == mv)).scalars():
                axes[a.axis_name] = {"label": a.label, "p_top": a.p_top}
        vulns = server_vulns(db, srv.server_id)
        if matched_id != srv.server_id:
            # vuln_links are written per LISTING: keep an advisory linked to the matched
            # listing, de-duplicated by advisory id (r11-222 class).
            extra = server_vulns(db, matched_id)
            seen = {v["id"] for v in vulns.get("vulns", [])}
            add = [v for v in extra.get("vulns", []) if v["id"] not in seen]
            if add:
                merged = vulns.get("vulns", []) + add
                merged.sort(key=lambda v: (_SEV_ORDER.get(v["severity"], 4), v["id"]))
                vulns = dict(vulns, vulns=merged, count=len(merged))
        if vulns.get("count"):
            summary["with_vulns"] += 1
        tier = srv.risk_tier or (axes.get("overall_risk", {}) or {}).get("label")
        # The public page hides the agent-payments (held-back) pool's labels until the hybrid
        # release, and served_tier.registry_target leaves the pool's registry tier stale on
        # purpose (app/rating_view.tier_hidden). Withhold tier, verdict and axes here too: with
        # the served model version above, the scan would otherwise hand those labels back.
        withheld = served_tier.is_hidden(srv.name, srv.description, srv.url, mv)
        stated = record_tier(db, srv.server_id) if withheld else None
        if withheld:        # what a public report, version floor or decided rating states still shows
            tier, axes = stated, {}
        if str(tier).upper() == "UNRATED":     # withheld: do not hand the label back through the axes
            axes.pop("overall_risk", None)
        if tier and tier_rank.get(str(tier).upper(), 0) > \
                tier_rank.get(str(summary["worst_tier"]).upper(), 0):
            summary["worst_tier"] = tier
        results.append({
            "name": e["name"], "hint": e["hint"], "status": "scored",
            "server_id": srv.server_id,
            **({"matched_server_id": matched_id} if matched_id != srv.server_id else {}),
            "registry_name": srv.name,
            "url": srv.url, "risk_tier": tier, "verdict": None if withheld else srv.verdict,
            **({"tier_withheld": True} if withheld and not stated else {}),
            "axes": axes,
            "vulns_status": vulns["status"],
            "vulns": vulns.get("vulns", []),
        })
    return {"summary": summary, "results": results}


@router.post("/scan")
def post_scan(body: ScanRequest, db: Session = Depends(get_session),
              principal: Principal = Depends(get_principal)) -> dict:
    entries = extract_servers(body.config)
    if not entries:
        raise HTTPException(status_code=400,
                            detail="no mcpServers found in the config")
    charge_lookup(db, principal, n=1)        # one lookup per scan (public cap)
    # Bound the registry identity resolution. scan_config -> _resolve_registry_server
    # runs a leading-wildcard ILIKE candidate prefilter PER config entry; it cannot use
    # a btree index, so a package or repository we do not hold seq-scans the full 600k+ registry -- a config of several
    # unknown servers pins the worker for the whole loop (the WEBUI-NIGHTLY-08c2083e
    # availability class). SET LOCAL statement_timeout makes the DB cancel a runaway
    # scan (fast honest 503); no-op on sqlite (dev/CI). Root cure (trigram /
    # lower(name) index) is a prod-schema change (HELD).
    arm_statement_timeout(db)
    try:
        return scan_config(db, body.config)
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status_code=503,
                detail=("config scan exceeded the read budget -- too many unresolved "
                        "servers to match against the registry right now; retry shortly"),
            ) from e
        raise


if __name__ == "__main__":
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for i in range(60):
        s.add(McpServerRegistry(server_id=f"noise-{i}", name=f"noise-{i}",
                                url=f"https://github.com/other/noise-{i}",
                                risk_tier="LOW", verdict="LOW"))
    s.add(McpServerRegistry(server_id="s-fork", name="inspector-fork",
                            url="https://github.com/anthropics/mcp-inspector-fork",
                            risk_tier="LOW", verdict="LOW"))
    s.add(McpServerRegistry(server_id="s1", name="mcp-inspector",
                            url="https://github.com/anthropics/mcp-inspector",
                            risk_tier="HIGH", verdict="HIGH"))
    s.add(McpLlmAxisScore(id=1, server_id="s1", axis_name="auth_strength",
                          label="WEAK", model_version="v3"))
    s.commit()

    cfg = json.dumps({"mcpServers": {
        "inspector": {"command": "npx", "args": ["-y", "github.com/anthropics/mcp-inspector"]},
        "fork-miss": {"command": "npx", "args": ["-y", "github.com/anthropics/mcp-inspector-unrelated"]},
        "mystery": {"command": "node", "args": ["./local.js"]},
    }})
    entries = extract_servers(cfg)
    assert len(entries) == 3
    out = scan_config(s, cfg)
    assert out["summary"]["scanned"] == 3
    assert out["summary"]["identified"] == 1 and out["summary"]["unknown"] == 2
    scored = [r for r in out["results"] if r["status"] == "scored"][0]
    assert scored["server_id"] == "s1" and scored["risk_tier"] == "HIGH"
    assert scored["axes"]["auth_strength"]["label"] == "WEAK"
    unk_names = {r["name"] for r in out["results"] if r["status"] == "unknown"}
    assert unk_names == {"fork-miss", "mystery"}
    print("PASS")
