"""identity_rules: one server, one identity, however many directories list it.

The registry holds one row per LISTING (a GitHub repo, its Glama page, its
PulseMCP page, its official MCP Registry entry, its npm and PyPI packages ...).
Public surfaces must show one assessment per SERVER. This module is the single
derivation of which listings are the same server. It is pure (no DB), so the
importer, the hourly sync, the guard and the tests all call the same code.

Why the repo URL alone is NOT the key (#1471, 2026-07-14): many distinct
servers share one repo (monorepos, one-repo-many-packages). Propagating a tier
by URL put one sibling's label on 70 different tools. So a listing joins a
group only when the evidence says it is the SAME server:

  base key      forge owner/repo (+ monorepo subdirectory when one is named),
                else the package (pkg:<eco>/<name>), else the remote endpoint
                (url:<host/path>), else the row itself (self:<server_id>).
  mirrors       re-publisher packages (@mseep/*, @iflow-mcp/* ...) are a
                different artifact from the original and are never merged.
  packages      if a repo key carries packages with 2+ distinct name signatures,
                each is its own server (multi-package repo); repo-level listings
                stay the repo's identity. One name on npm AND PyPI is one server.
  names         listings under one repo are split by display name only when a
                directory lists 2+ different names there (the #1471 codespar
                case); otherwise a differing display name is the same server.
  forks         a scoped npm package joins a repo only if its scope is the
                repo owner's (the same name, not one that only starts like it), or the
                repo side names the package; a fork still naming the original repo
                stands alone.
  proof         an unscoped npm package or a PyPI package has no owner in its name, and
                its repository field is its own statement. It joins the repo when the
                repo's side names it: a proven link (identity_judge reads the repo's
                manifest), a directory page of the repo that states the package, or an
                official registry entry in the repo owner's namespace. Until then it
                stands alone.
  unproven      a package that may well be the repo's, but whose claim nobody on the repo's
                side backs, gets an identity of its own inside the repo's base group
                (<repo>#claim:<package>). It still counts when deciding whether the repo
                holds several servers, so setting it apart never pulls other rows together.
  endpoints     only real MCP endpoints (query kept), never homepages or
                directory listing pages.

Canonical member of a merged group (the one listing whose assessment every
alias serves): sticky (the current canonical stays while it is still a member
and still the best-evidenced choice), else a member with a published tier,
then by source priority, then lowest server_id. Deterministic and total.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable, Optional

RULES_VERSION = "identity-v2.9"

# Owner rules in force, each separately decided. parse_listing(owner_rules=...) runs the grouping without
# one of them, which is how tools/evidence/identity_owner_dry_run.py compares before and after.
#   scope_equal    an npm scope is the repository owner's only when the names are equal
#   package_proof  an unscoped npm package or a PyPI package joins a repository only when the repository's side names it
OWNER_RULES = frozenset({"scope_equal", "package_proof"})

SCORED_TIERS = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})

# Lower = preferred as canonical when tiers tie. Repo listings carry the README
# the scorer reads; package listings are thinner.
SOURCE_PRIORITY = {
    "github": 1, "mcp_registry": 2, "official": 2, "mcp-registry": 2, "registry": 2,
    "glama": 3, "pulsemcp": 4, "smithery": 5, "npm": 6, "npm_official": 6, "pypi": 7,
    "candidate_promoter": 8,
}

# Re-publishers: packages that repackage someone else's repo. Never merged.
MIRROR_PREFIXES = ("@mseep/", "@iflow-mcp/", "mseep-", "iflow-mcp-", "iflow-mcp_",
                   "@mcpflow.io/", "@pseem/", "@mcp-registry/")

# Directory / package-index hosts: their URLs are listing pages, never a server endpoint.
DIRECTORY_HOSTS = ("registry.modelcontextprotocol.io", "glama.ai", "pulsemcp.com", "smithery.ai",
                   "npmjs.com", "npmjs.org", "pypi.org", "mcp.so", "mcpservers.org", "github.com",
                   "gitlab.com", "bitbucket.org", "codeberg.org")

# Endpoint hosts that many unrelated servers share in their docs (never an identity).
_PLACEHOLDER_HOSTS = {"localhost", "0.0.0.0", "example.com", "example.org", "example.net",
                      "host.docker.internal"}
_PLACEHOLDER_SUFFIXES = (".example.com", ".example", ".localhost", ".local", ".test",
                         ".invalid")

# Platform-binary package suffixes (mcp-cron-linux-arm64, jira-mcp-server-win32-x64).
_PLATFORM = re.compile(r"[-_.](?:linux|darwin|win32|windows|macos|freebsd|android)"
                       r"(?:[-_.](?:x64|arm64|ia32|x86|x86_64|amd64|arm|armv7l))?"
                       r"(?:[-_.](?:gnu|musl|msvc|gnueabihf))?(?:[-_.]baseline)?$")

PACKAGE_SOURCES = {"npm": "npm", "npm_official": "npm", "pypi": "pypi"}
# The official MCP Registry: it grants the namespace io.github.<owner>/ only to that GitHub owner.
REGISTRY_SOURCES = {"mcp_registry", "official", "mcp-registry", "registry"}
_REGISTRY_OWNER = re.compile(r"io\.github\.([^/]+)/", re.I)

_FORGE = re.compile(r"^(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)/([^/#?\s]+)/([^/#?\s]+)(.*)$")
_TREE = re.compile(r"^/(?:tree|blob|src)/[^/]+/(.+)$")
# Words that say "this is an MCP server" and nothing about which one.
_SERVER_GENERIC = {"mcp", "server", "servers", "model", "context", "protocol", "the", "official", "for"}
# Library/packaging words: ignored when comparing names, but a package made only of
# them ('@kubb/plugin-ts') is a sibling library, not the owner's server.
_LIBRARY_WORDS = {"py", "js", "ts", "node", "python", "plugin", "tool", "tools", "api"}
_NAME_NOISE = _SERVER_GENERIC | _LIBRARY_WORDS


# --------------------------------------------------------------------------- parsing
def _meta(metadata) -> dict:
    if isinstance(metadata, dict):
        return metadata
    if not metadata or not str(metadata).lstrip().startswith("{"):
        return {}
    try:
        j = json.loads(metadata)
    except (ValueError, TypeError):
        return {}
    return j if isinstance(j, dict) else {}


def _strip_url(u: str) -> str:
    u = str(u).strip().lower()
    u = re.sub(r"^git\+", "", u)
    u = re.sub(r"^(git|ssh)://git@", "", u)
    u = re.sub(r"^git@([^:]+):", r"\1/", u)
    u = re.sub(r"^[a-z]+://", "", u)
    u = re.sub(r"^www\.", "", u)
    u = u.split("#", 1)[0].split("?", 1)[0]
    return u.rstrip("/")


def norm_repo(u, directory: Optional[str] = None) -> Optional[str]:
    """Forge URL -> 'github.com/owner/repo[//subdir]'. None if not a forge repo URL."""
    if not u or not isinstance(u, str):
        return None
    s = _strip_url(u)
    m = _FORGE.match(s)
    if not m:
        return None
    host, owner, repo, rest = m.groups()
    repo = re.sub(r"\.git$", "", repo)
    if not owner or not repo or owner in ("orgs", "topics", "search", "sponsors"):
        return None
    sub = None
    t = _TREE.match(rest or "")
    if t:
        sub = t.group(1)
    if directory and isinstance(directory, str) and directory.strip(" ./"):
        sub = directory
    key = f"{host}/{owner}/{repo}"
    if sub:
        sub = re.sub(r"/+", "/", sub.strip().lower().strip("/"))
        sub = re.sub(r"^\./", "", sub)
        if sub and sub not in (".", ""):
            key += "//" + sub
    return key


def norm_endpoint(u) -> Optional[str]:
    """A remote MCP endpoint key, or None. Homepages and directory/listing pages are
    NOT endpoints (identity-v1 merged 309 registry search URLs and vendor homepages)."""
    if not u or not isinstance(u, str) or not re.match(r"^\s*https?://", u, re.I):
        return None
    raw = u.strip()
    s = re.sub(r"^[a-z]+://", "", raw.lower())
    s = re.sub(r"^www\.", "", s).split("#", 1)[0]
    host, _, rest = s.partition("/")
    path, _, query = rest.partition("?")
    path = path.rstrip("/")
    if not host or any(host == d or host.endswith("." + d) for d in DIRECTORY_HOSTS):
        return None
    hostname = host[1:].split("]", 1)[0] if host.startswith("[") else host.split(":", 1)[0]
    if hostname in _PLACEHOLDER_HOSTS or hostname.endswith(_PLACEHOLDER_SUFFIXES) \
            or re.match(r"^(127\.|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|169\.254\.)",
                        hostname) \
            or hostname in ("::1", "::", "0.0.0.0") \
            or re.search(r"(^|[.-])(your|example|placeholder)[-.]", hostname):
        return None             # loopback / docs placeholder: shared by unrelated servers
    looks_mcp = (host.startswith("mcp.") or re.search(r"(^|[/._-])(mcp|sse)($|[/._-])", path))
    if not path or not looks_mcp:
        return None
    return "url:" + host + "/" + path + (("?" + query) if query else "")


def _tokens(s: str) -> list:
    out = []
    for t in re.split(r"[^a-z0-9]+", s):
        if not t:
            continue
        # glued-on 'mcp' ("reinvent2025mcp", "mcpgithub")
        if t != "mcp" and t.endswith("mcp") and len(t) > 6:
            t = t[:-3]
        elif t != "mcp" and t.startswith("mcp") and len(t) > 6:
            t = t[3:]
        out.append(t)
    return out


def name_sig(name, drop=()) -> str:
    """'@supabase/mcp-server-supabase', 'Supabase MCP Server', 'supabase-mcp' -> 'supabase'.
    drop: owner/scope tokens to ignore when comparing names within one repo."""
    if not name:
        return ""
    s = str(name).strip().lower()
    s = s.split("/")[-1] if "/" in s else s
    s = s.lstrip("@")
    s = _PLATFORM.sub("", s)
    toks = _tokens(s)
    if not toks:
        # Non-ASCII names ('天气助手') used to collapse to "" and match every root.
        raw = re.sub(r"\s+", " ", s).strip()
        return ("u:" + raw) if raw else ""
    kept = [t for t in toks if t not in _NAME_NOISE and t not in drop]
    if not kept:
        kept = [t for t in toks if t not in _NAME_NOISE]
    if not kept and re.search(r"[^\x00-\x7f]", s):
        # 'mcp 天气助手': the distinguishing part is the non-ASCII text, not 'mcp'
        return "u:" + re.sub(r"\s+", " ", s).strip()
    return "".join(kept or toks)


def _owner_tokens(repo_key: str) -> tuple:
    parts = repo_key.split("/")
    owner = parts[1] if len(parts) > 1 else ""
    toks = [t for t in re.split(r"[^a-z0-9]+", owner) if t]
    return tuple(toks + ["".join(toks)]) if toks else ()


def _scope_tokens(pkg: Optional[str]) -> tuple:
    if pkg and pkg.startswith("npm/@"):
        sc = pkg[len("npm/@"):].split("/", 1)[0]
        toks = [t for t in re.split(r"[^a-z0-9]+", sc) if t]
        return tuple(toks + ["".join(toks)])
    return ()


def _same(sig: str, roots) -> bool:
    """Exact signature match only. Containment ("pare-docker" contains "pare") merged
    monorepo children into their root in the v2.1 review, so it is not used."""
    return (not sig) or sig in {r for r in roots if r}


def is_mirror(pkg_name: Optional[str]) -> bool:
    return bool(pkg_name) and str(pkg_name).lower().startswith(MIRROR_PREFIXES)


@dataclass(frozen=True)
class Listing:
    server_id: str
    source: str
    name: str
    url: Optional[str]
    risk_tier: Optional[str]
    repo: Optional[str]          # forge key, possibly with //subdir
    package: Optional[str]       # 'npm/<name>' | 'pypi/<name>'
    mirror: bool
    endpoint: Optional[str]
    claimed_repo: Optional[str] = None   # repo a package points at without proof (detached)
    unproven: bool = False               # ... and proof is worth looking for (identity_judge)

    @property
    def scored(self) -> bool:
        return (self.risk_tier or "").strip().upper() in SCORED_TIERS


def _package_of(source: str, name: str, meta: dict) -> Optional[str]:
    eco = PACKAGE_SOURCES.get(source)
    pname = None
    if eco:
        pname = meta.get("name") or meta.get("package") or name
    else:
        # Directory listings that name their package (MCP registry server.json, Glama).
        pk = meta.get("packages")
        if isinstance(pk, list) and len(pk) == 1 and isinstance(pk[0], dict):
            reg = str(pk[0].get("registry_name") or pk[0].get("registry_type")
                      or pk[0].get("registryType") or "").lower()
            eco = "npm" if reg == "npm" else ("pypi" if reg == "pypi" else None)
            pname = pk[0].get("name") or pk[0].get("identifier")
        for k, e in (("npm_package", "npm"), ("pypi_package", "pypi")):
            if not eco and meta.get(k):
                eco, pname = e, meta.get(k)
    if not eco or not pname or not isinstance(pname, str):
        return None
    pname = pname.strip().lower()
    if eco == "pypi":
        pname = re.sub(r"[-_.]+", "-", pname)
    return f"{eco}/{pname}"


_FORK_MARK = re.compile(r"(fork|forked|clone|mirror|copy)")


def _scope_matches_owner(a: str, b: str) -> bool:
    """npm scope vs repo owner, alphanumerics only: the same name. Anyone may register a scope, so a
    shared beginning says nothing about who holds it."""
    return bool(a) and a == b


def _scope_near_owner(a: str, b: str) -> bool:
    """Equal, or one a prefix of the other when the shorter is >= 3 chars and the extra part is not a
    fork marker. Never enough to join on its own: it only says which pairs are worth proving."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return (len(short) >= 3 and long_.startswith(short)
            and not _FORK_MARK.search(long_[len(short):]))


def registry_owner_is(source: str, name: str, repo: str) -> bool:
    """Is this an official registry entry in the repository owner's own namespace?"""
    m = _REGISTRY_OWNER.match(name or "") if source in REGISTRY_SOURCES else None
    return bool(m) and repo.startswith("github.com/" + m[1].lower() + "/")


def parse_listing(server_id, registry_source, url, name, metadata, risk_tier=None,
                  owner_rules=OWNER_RULES) -> Listing:
    source = (registry_source or "").strip().lower()
    meta = _meta(metadata)
    repo_field = meta.get("repository") or meta.get("repository_url") or meta.get("repo_url") \
        or meta.get("repo") or meta.get("github_url") or meta.get("source_code_url")
    directory = None
    if isinstance(repo_field, dict):
        directory = repo_field.get("directory") or repo_field.get("subfolder")
        repo_field = repo_field.get("url") or repo_field.get("source")
    repo = norm_repo(repo_field, directory) or norm_repo(url)
    if not repo and source == "candidate_promoter":
        slug = (url or name or "").strip()
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
            repo = norm_repo("https://github.com/" + slug)
    package = _package_of(source, name or "", meta)
    claimed, unproven = None, False
    if repo and package and package.startswith("npm/@"):
        # A scoped package joins a repo only when its scope is the repo owner's
        # (forks keep the original's repository field: identity-v1 merged them).
        scope = package[len("npm/@"):].split("/", 1)[0]
        owner = repo.split("/")[1] if repo.count("/") >= 2 else ""
        a, b = re.sub(r"[^a-z0-9]", "", scope), re.sub(r"[^a-z0-9]", "", owner)
        same = _scope_matches_owner(a, b)
        if not same and _scope_near_owner(a, b):
            same = "scope_equal" not in owner_rules or registry_owner_is(source, name, repo)
        if not same:
            claimed, repo, unproven = repo, None, _scope_near_owner(a, b)
    elif repo and package and source in PACKAGE_SOURCES and "package_proof" in owner_rules:
        claimed, repo, unproven = repo, None, True
    mirror = is_mirror(package.split("/", 1)[1] if package else None) or is_mirror(name)
    return Listing(server_id=str(server_id), source=source, name=name or "", url=url,
                   risk_tier=risk_tier, repo=repo, package=package, mirror=mirror,
                   endpoint=None if repo else norm_endpoint(url), claimed_repo=claimed,
                   unproven=unproven and not mirror)


def base_key(l: Listing) -> str:
    if l.mirror:
        # A re-publisher never joins the original's repo, with or without a package.
        return ("pkg:" + l.package) if l.package else "self:" + l.server_id
    if l.repo:
        return l.repo
    if l.unproven:
        return l.claimed_repo       # decided with the repo's group, never joined to it (_split_group)
    if l.package:
        return "pkg:" + l.package
    if l.endpoint:
        return l.endpoint
    return "self:" + l.server_id


# --------------------------------------------------------------------------- grouping
CLAIM = "#claim:"                # identity key of an unproven package: <repo>#claim:<package>


@dataclass(frozen=True)
class Assignment:
    server_id: str
    base_key: str
    identity_key: str
    identity_class: str   # single | merged | multi_package | distinct_name | mirror
    canonical_server_id: str
    rule: str = RULES_VERSION


def _repo_sig(repo_key: str) -> str:
    tail = repo_key.split("//", 1)
    if len(tail) == 2:
        return name_sig(tail[1].rstrip("/").split("/")[-1])
    return name_sig(repo_key.rsplit("/", 1)[-1])


def _split_group(bkey: str, members: list) -> dict:
    """base key group -> {identity_key: [listings]} with class per identity key."""
    out: dict = {}
    cls: dict = {}
    if bkey.startswith(("pkg:", "url:", "self:")):
        out[bkey] = list(members)
        cls[bkey] = "mirror" if any(m.mirror for m in members) else None
        return {"groups": out, "cls": cls}
    own = _owner_tokens(bkey)
    claims = [m for m in members if m.unproven]
    for m in claims:
        out.setdefault(CLAIM.join((bkey, m.package)), []).append(m)
        cls[CLAIM.join((bkey, m.package))] = None
    placed = [m for m in members if not m.unproven]     # members (claims included) stay the evidence below
    if not placed:
        return {"groups": out, "cls": cls}

    rsig0 = _repo_sig(bkey)

    def psig(m):
        if not m.package:
            return None
        pname = m.package.split("/", 1)[1]
        drop = own + _scope_tokens(m.package)
        bare = pname.split("/")[-1]
        toks = _tokens(_PLATFORM.sub("", bare))
        rest = [t for t in toks if t not in drop]
        if toks and m.package.startswith("npm/@") and all(t in _SERVER_GENERIC for t in rest):
            # '@railway/mcp-server': nothing but the owner and server words -> the owner's server
            # ('@kubb/plugin-ts' has library words, so it keeps its own signature)
            return rsig0
        return name_sig(pname, drop)

    def nsig(m):
        return name_sig(m.name, own)
    # The same server published to npm AND PyPI is one server: packages are
    # distinguished by name signature, not by ecosystem.
    psigs = sorted({psig(m) for m in members if m.package and not m.mirror})
    rsig = _repo_sig(bkey)
    osig = "".join(own[:-1]) if own else ""
    roots = (rsig, name_sig(rsig, own), osig)
    # A lone package whose name is not the repo's (a collection repo publishing one
    # child) is treated like a multi-package repo: it does not absorb the repo rows.
    if len(psigs) >= 2 or (len(psigs) == 1 and _lone_child(bkey, members, psigs[0], roots, own)):
        for m in placed:
            sig = psig(m) if m.package else nsig(m)
            # Repo-level rows stay on the bare repo key unless a package's signature
            # equals theirs exactly; never pulled into some other child package.
            if m.package or sig in psigs:
                k = f"{bkey}#pkg:{sig}"
                out.setdefault(k, []).append(m)
                cls[k] = "multi_package"
            elif _same(sig, roots):
                out.setdefault(bkey, []).append(m)
                cls.setdefault(bkey, None)
            else:
                k = f"{bkey}#name:{sig}"
                out.setdefault(k, []).append(m)
                cls[k] = "distinct_name"
        return {"groups": out, "cls": cls}
    single = psigs[0] if psigs else None
    roots = roots + (single,)
    # Split on display name only with evidence that the repo holds several servers:
    # one directory listing 2+ different names under this key. A directory's display
    # name differing from the repo slug ("Tembo MCP Server" vs tembo/mcp) is not evidence,
    # and a name matching the repo, its owner or its package always joins.
    names_by_source: dict = {}
    for m in members:
        if not m.package:
            sig = nsig(m)
            if not _same(sig, roots):
                names_by_source.setdefault(m.source, set()).add(sig)
    if not any(len(v) >= 2 for v in names_by_source.values()):
        out[bkey] = placed
        cls[bkey] = None
        return {"groups": out, "cls": cls}
    for m in placed:
        sig = nsig(m)
        if m.package or _same(sig, roots):
            out.setdefault(bkey, []).append(m)
            cls.setdefault(bkey, None)
        else:
            k = f"{bkey}#name:{sig}"
            out.setdefault(k, []).append(m)
            cls[k] = "distinct_name"
    return {"groups": out, "cls": cls}


def _lone_child(bkey, members, psig, roots, own) -> bool:
    """Is a repo's only package a separate server (a collection repo publishing one
    child)? It stays the repo's own package when its signature is the repo's, when it
    is owner-scoped (scoped, with a meaningful non-library word), or when every
    meaningful word of its name comes from the repo or owner. A package made only of
    library words ('@acme/api') is compared without the repo's library words, so it
    stands apart as a sibling library.
    Recovery: when the only extra words are a leading owner stem ('lazymac' for owner
    'lazymac2x') or a 'cli' / 'sdk'-beside-'mcp' wrapper word, it is still the repo's
    package, but only if it also shares a word with the repo name (an org-level
    'aws-cli' must not attach to one aws/bedrock-mcp server)."""
    if _same(psig, roots):
        return False
    repo_tail = bkey.split("//", 1)[-1].rsplit("/", 1)[-1]
    tail_raw = _tokens(repo_tail)
    owner_raw = re.sub(r"[^a-z0-9]", "", bkey.split("/")[1]) if bkey.count("/") >= 2 else ""
    for m in members:
        if not m.package or m.mirror:
            continue
        bare = m.package.split("/", 1)[1].split("/")[-1]
        toks = _tokens(_PLATFORM.sub("", bare))
        if all(t in _SERVER_GENERIC for t in toks):
            toks = _tokens(bare)        # 'mcp-macos': the OS word IS the name
        words = {t for t in toks if t not in _NAME_NOISE}
        library_only = not words
        if library_only:
            words = {t for t in toks if t not in _SERVER_GENERIC}
            tail_words = {t for t in tail_raw if t not in _NAME_NOISE}
        else:
            tail_words = {t for t in tail_raw if t not in _SERVER_GENERIC}
        if m.package.startswith("npm/@") and not library_only:
            return False                # scoped packages left attached are owner-scoped
        if not words:
            continue
        repo_words = tail_words | set(own)
        extra = words - repo_words
        if not extra:
            return False                # every meaningful word comes from the repo/owner
        extra = {t for t in extra
                 if not (len(t) >= 4 and owner_raw.startswith(t))
                 and t != "cli" and not (t == "sdk" and "mcp" in toks)}
        if not extra and words & tail_words:
            return False                # owner-stem / cli / sdk wrapper of this repo's server
    return True


def _pick_canonical(members: list, current: Optional[str]) -> str:
    def rank(m):
        plat = bool(m.package and _PLATFORM.search(m.package))
        return (0 if m.scored else 1, plat, SOURCE_PRIORITY.get(m.source, 9), m.server_id)
    best = min(members, key=rank)
    if current:
        cur = next((m for m in members if m.server_id == current), None)
        # Sticky unless the current one lost (or never had) a published tier
        # while another member has one.
        if cur is not None and (cur.scored or not best.scored):
            return cur.server_id
    return best.server_id


def assign(listings: Iterable[Listing], current_canonical: Optional[dict] = None) -> list:
    """All listings that share base keys -> one Assignment per listing.

    current_canonical: {identity_key: canonical_server_id} already stored (stickiness).
    Pass complete base-key groups: a group split across calls is decided wrong.
    """
    current_canonical = current_canonical or {}
    listings = list(listings)
    # A detached package rejoins the repo it points at when a directory row on that repo names
    # that exact package (glama name, registry packages[].identifier). A bare display name can be
    # the repo's own, so it counts only for a scoped package; a registry entry counts for an
    # unscoped one only in the repo owner's namespace.
    named: dict = {}
    stated: dict = {}
    for l in listings:
        if l.repo and not l.package and l.name:
            named.setdefault(l.repo, set()).add(l.name.strip().lower())
        elif l.repo and l.package and not l.mirror and l.source not in PACKAGE_SOURCES:
            named.setdefault(l.repo, set()).add(l.package.split("/", 1)[1])
            if l.source not in REGISTRY_SOURCES or registry_owner_is(l.source, l.name, l.repo):
                stated.setdefault(l.repo, set()).add(l.package)

    def _named_by_repo(l):
        if l.package.startswith("npm/@"):
            return l.package.split("/", 1)[1] in named.get(l.claimed_repo, ())
        return l.package in stated.get(l.claimed_repo, ())
    if named:
        from dataclasses import replace
        listings = [replace(l, repo=l.claimed_repo, endpoint=None, unproven=False)
                    if (l.claimed_repo and not l.mirror and l.package and _named_by_repo(l))
                    else l for l in listings]
    by_base: dict = {}
    for l in listings:
        by_base.setdefault(base_key(l), []).append(l)
    out = []
    for bkey, members in by_base.items():
        split = _split_group(bkey, members)
        for ikey, grp in split["groups"].items():
            canon = _pick_canonical(grp, current_canonical.get(ikey))
            c = split["cls"].get(ikey)
            if c is None:
                c = "merged" if len(grp) > 1 else "single"
            for m in grp:
                out.append(Assignment(m.server_id, bkey, ikey, c, canon))
    return out
