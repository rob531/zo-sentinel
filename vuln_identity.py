"""vuln_identity.py -- deterministic identity extraction for vuln linkage.

THE LINE (2026-07-02 council): vuln linkage is EXACT-MATCH ONLY, never fuzzy /
embedding. Both sides (a registry server's url/name, an advisory's package/repo)
are normalized to the SAME canonical identity keys here, so the linker is a
pure set-intersection with confidence 1.0. Pure functions, stdlib only,
unit-testable, no DB.

Canonical keys:
  repo:<host>/<owner>/<name>    e.g. repo:github.com/anthropics/mcp-inspector
  pkg:<ecosystem>/<name>        e.g. pkg:npm/@modelcontextprotocol/inspector

Two exact identities are added when VULN_LINK_PACKAGE_IDENTITY=1 (off unless set, so merging
this changes no link until the switch is decided):
  * a listing whose link IS the registry's own page for a package (npmjs.com/package/<name>,
    pypi.org/project/<name>) is that package;
  * a PyPI name is compared the way PyPI compares it (PEP 503: runs of - _ . are one -), so
    p_kg.mcp and p-kg-mcp are one project.
Both are still exact matches: no name is guessed, only spelled the registry's way.

Under the same switch an advisory is attached to a repository only when that repository is the
advisory's OWN (own_repositories), never because the advisory merely mentions it (a fix commit in
another project, a researcher's write-up, an issue elsewhere). Records ingested under that rule
carry OWN_REPO_RULE among their identities; under the switch the linker links only those.

Two more limits under the switch, both about WHICH LISTING an advisory lands on (link_basis):
  * a listing that is a folder inside a repository is not that repository, so it takes no
    repository link (an advisory for one package of a shared repository does not land on the
    folders of the others);
  * a package a listing merely declares in its metadata (a fork keeps its parent's package name,
    a project lists a dependency) links only when the advisory's own repository is the listing's
    AND the listing is named as that package; otherwise the repository rule decides;
  * a repository the register lists two or more folders of as servers of their own holds
    several servers and is none of them, so no listing takes a repository link from it.
"""
from __future__ import annotations
from url_host_match import host_is

import os
import re
from typing import List, Optional, Set

SWITCH = "VULN_LINK_PACKAGE_IDENTITY"
OWN_REPO_RULE = "rule:own-repo/1"
_FILED = re.compile(r"github\.com/[^/]+/[^/]+/security/advisories/", re.IGNORECASE)
_NPM_PAGE = re.compile(
    r"^(?:https?://)?(?:www\.)?npmjs\.com/package/((?:@[A-Za-z0-9._~-]+/)?[A-Za-z0-9._~-]+)"
    r"(?:/v/[^/?#]+)?/?(?:[?#].*)?$", re.IGNORECASE)
_PYPI_PAGE = re.compile(
    r"^(?:https?://)?(?:www\.)?pypi\.org/project/([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:/[^/?#]+)?/?(?:[?#].*)?$", re.IGNORECASE)


def wide() -> bool:
    return os.environ.get(SWITCH, "").strip() == "1"


def canonical(key: str) -> str:
    """A stored identity key spelled as today's rules spell it. Advisories keep the keys made at
    ingest, so the linker passes them through here instead of re-ingesting every record."""
    if wide() and isinstance(key, str) and key.startswith("pkg:pypi/"):
        return "pkg:pypi/" + re.sub(r"[-_.]+", "-", key[len("pkg:pypi/"):])
    return key


def package_page_key(url: Optional[str]) -> Optional[str]:
    """pkg:<ecosystem>/<name> when `url` is the registry's own page for one package, else None."""
    if not url or not wide():
        return None
    text = url.strip()
    m = _NPM_PAGE.match(text)
    if m:
        return pkg_key("npm", m.group(1))
    m = _PYPI_PAGE.match(text)
    return pkg_key("pypi", m.group(1)) if m else None

_GIT_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")
_REPO_RX = re.compile(
    r"(?:https?://|git@|www\.)?"
    r"(github\.com|gitlab\.com|bitbucket\.org)[/:]"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/#?].*)?$",
    re.IGNORECASE)


def repo_key(url: Optional[str]) -> Optional[str]:
    """Canonical repo identity from any git URL form, or None."""
    if not url:
        return None
    m = _REPO_RX.search(url.strip())
    if not m:
        return None
    host, owner, name = m.group(1).lower(), m.group(2).lower(), m.group(3).lower()
    if name.endswith(".git"):
        name = name[:-4]
    return f"repo:{host}/{owner}/{name}"


def pkg_key(ecosystem: Optional[str], name: Optional[str]) -> Optional[str]:
    """Canonical package identity. Ecosystem lowercased to a stable token."""
    if not ecosystem or not name:
        return None
    eco = ecosystem.strip().lower()
    eco = {"pypi": "pypi", "npm": "npm", "go": "go", "github": "github",
           "cargo": "cargo", "rubygems": "rubygems"}.get(eco, eco)
    return canonical(f"pkg:{eco}/{name.strip().lower()}")


_FOLDER = re.compile(r"(github\.com|gitlab\.com|bitbucket\.org)/[^/]+/[^/]+/(?:-/)?(?:tree|blob|src)/[^/?#]+/[^?#]",
                     re.IGNORECASE)


def is_repo_folder(url: Optional[str]) -> bool:
    """True when the link points at a folder or file inside a repository, not at the repository."""
    return bool(url) and bool(_FOLDER.search(url.strip()))


def server_identity_sources(url: Optional[str], name: Optional[str], meta: Optional[dict] = None) -> dict:
    """{identity key: where the listing gets it}: "page" (its link is the registry page),
    "repo" (its link or name is the repository), "declared" (package named in its metadata)."""
    out: dict = {}
    if isinstance(meta, dict):
        pk = pkg_key(meta.get("ecosystem"), meta.get("package"))
        if pk:
            out[pk] = "declared"
    for key in server_identities(url, name, None):
        out[key] = "repo" if key.startswith("repo:") else "page"
    return out


def _plain(text: Optional[str]) -> str:
    return re.sub(r"[-_.]+", "-", (text or "").strip().lower())


def names_package(listing_name: Optional[str], package: Optional[str]) -> bool:
    """True when the listing is NAMED as the package (whole name, or the name without its npm scope)."""
    mine, theirs = _plain(listing_name), _plain(package)
    return bool(mine) and bool(theirs) and mine in (theirs, _plain(bare_name(package)))


_FOLDER_PATH = re.compile(r"/(?:-/)?(?:tree|blob|src)/[^/?#]+/([^?#]+)", re.IGNORECASE)


def shared_roots(entries) -> Set[str]:
    """Repository keys that hold several servers: the register lists two or more different folders
    inside them as servers of their own. `entries` are (repo key, listing name, listing url).
    Such a repository is not any one of its servers, so no listing takes a repository link from
    it. (Listing names do not decide this: directories give one server several names.)"""
    folders: dict = {}
    for key, _name, url in entries:
        if key and is_repo_folder(url):
            m = _FOLDER_PATH.search(url.strip())
            if m:
                folders.setdefault(key, set()).add(m.group(1).strip("/").lower())
    return {key for key, got in folders.items() if len(got) > 1}


def link_basis(advisory_keys: Set[str], package: Optional[str], key: str, source: str,
               listing_repo: Optional[str], listing_url: Optional[str],
               listing_name: Optional[str] = None, shared: bool = False) -> Optional[str]:
    """The basis a link on `key` is stored with, or None when today's rules make no link.
    `advisory_keys` is linkable(stored identities); `shared` says the repository holds several
    servers (shared_roots). With the switch unset this is the old answer."""
    if key not in advisory_keys:
        return None
    if not wide():
        return "repo_exact" if key.startswith("repo:") else "package_exact"
    if key.startswith("repo:"):
        if shared or is_repo_folder(listing_url):
            return None
        # the listing itself is named as the advisory's package: its own, however the repository is spelled
        return "repo_exact" if names_package(listing_name, package) else repo_basis(key, package)
    if source == "declared" and not (listing_repo and listing_repo in advisory_keys
                                     and names_package(listing_name, package)):
        return None          # a declared package is the listing's own only when the listing is named as it
    return "package_exact"


def _name_github_path(name: str) -> Optional[str]:
    """The github.com/owner/repo part of a registry NAME, or None.

    Leading host (github.com/o/r) -> the name itself. A path prefix before an exact
    github.com segment (mcp/github.com/o/r, some registries namespace names this way) ->
    from that segment on. A segment that only contains github.com (alice/github.com-mcp)
    is a repo name, not a host, so it returns None and the caller reads owner/name."""
    if host_is(name, "github.com"):
        return name
    if "://" in name:
        return None
    parts = name.strip().split("/")
    for i in range(1, len(parts) - 2):
        if host_is(parts[i], "github.com") and "." in parts[i] and ":" not in parts[i]:
            return "/".join(parts[i:])
    return None


def server_identities(url: Optional[str], name: Optional[str],
                      meta: Optional[dict] = None) -> Set[str]:
    """Every canonical identity a registry server can be matched on. Derived
    from its url (repo) + any package coordinates in metadata. Conservative:
    only emits keys it can build deterministically."""
    ids: Set[str] = set()
    rk = repo_key(url)
    if rk:
        ids.add(rk)
    page = package_page_key(url)
    if page:
        ids.add(page)
    # A bare github.com/owner/name in the NAME field (some registries store it).
    name = name.strip() if isinstance(name, str) else name
    if name and (host_is(name, "github.com") or "/" in name):
        gh = _name_github_path(name)
        rk2 = repo_key(gh if gh else f"github.com/{name}")
        if rk2:
            ids.add(rk2)
    if isinstance(meta, dict):
        eco, pkg = meta.get("ecosystem"), meta.get("package")
        pk = pkg_key(eco, pkg)
        if pk:
            ids.add(pk)
    return ids


def bare_name(package: Optional[str]) -> str:
    """A package name without its npm scope, lower case: @scope/name -> name."""
    text = (package or "").strip().lower()
    return text.split("/", 1)[1] if text.startswith("@") and "/" in text else text


def own_repositories(package: Optional[str], references: Optional[list]) -> Set[str]:
    """The repositories an advisory is ABOUT, from its typed references ({"type","url"} as OSV
    writes them). First rule that names any wins:
      1. references of type PACKAGE (the record's own statement of where the package lives);
      2. the repository the advisory is filed in (.../security/advisories/...);
      3. a referenced repository named exactly as the package.
    A repository that is only mentioned is never returned."""
    refs = [r for r in (references or []) if isinstance(r, dict) and isinstance(r.get("url"), str)]
    stated = {repo_key(r["url"]) for r in refs if str(r.get("type") or "").upper() == "PACKAGE"}
    stated.discard(None)
    if stated:
        return stated
    filed = {repo_key(r["url"]) for r in refs if _FILED.search(r["url"])}
    filed.discard(None)
    if filed:
        return filed
    name = bare_name(package)
    named = {repo_key(r["url"]) for r in refs}
    named.discard(None)
    return {k for k in named if name and k.rsplit("/", 1)[1] == name}


def repo_basis(key: str, package: Optional[str]) -> str:
    """How a repository link reads: repo_exact when the advisory's package carries the
    repository's own name (or @owner/name), repo_other_package when the advisory names a
    differently named package kept in that repository (a monorepo's sibling, for one)."""
    owner_name = key.split("/", 1)[1] if "/" in key else ""
    text = (package or "").strip().lower()
    if (not text or _plain(bare_name(text)) == _plain(owner_name.rsplit("/", 1)[-1])
            or _plain(text.lstrip("@")) == _plain(owner_name)):
        return "repo_exact"
    return "repo_other_package"


def advisory_identities(ecosystem: Optional[str], package: Optional[str],
                        source_url: Optional[str],
                        repo_refs: Optional[List[str]] = None,
                        references: Optional[list] = None) -> Set[str]:
    """Every canonical identity an advisory can be matched on: its package coordinate + its
    repositories. With the switch set and typed `references` given, only its own repositories
    (own_repositories) and the OWN_REPO_RULE mark; otherwise any referenced repository, as before."""
    ids: Set[str] = set()
    pk = pkg_key(ecosystem, package)
    if pk:
        ids.add(pk)
    if wide() and references is not None:
        ids |= own_repositories(package, references)
        if ids:
            ids.add(OWN_REPO_RULE)
        return ids
    for ref in (repo_refs or []):
        rk = repo_key(ref)
        if rk:
            ids.add(rk)
    return ids


def linkable(identities) -> Set[str]:
    """The stored identities of one advisory that may make a link under today's rules. With the
    switch set, only records ingested under OWN_REPO_RULE link at all: a row the latest ingest
    did not rewrite is one its publisher withdrew or the feed dropped, or one not refreshed yet,
    and it makes no new link."""
    keys = {canonical(k) for k in identities or [] if isinstance(k, str)}
    if wide() and OWN_REPO_RULE not in keys:
        return set()
    keys.discard(OWN_REPO_RULE)
    return keys


if __name__ == "__main__":
    assert repo_key("https://github.com/Anthropics/MCP-Inspector") == \
        "repo:github.com/anthropics/mcp-inspector"
    assert repo_key("git@github.com:owner/repo.git") == "repo:github.com/owner/repo"
    assert repo_key("https://github.com/o/r/tree/main/sub") == "repo:github.com/o/r"
    assert repo_key("https://example.com/notrepo") is None
    assert repo_key(None) is None
    assert pkg_key("npm", "@modelcontextprotocol/inspector") == \
        "pkg:npm/@modelcontextprotocol/inspector"
    assert pkg_key("PyPI", "Requests") == "pkg:pypi/requests"
    # exact-match intersection is the whole game
    sids = server_identities("https://github.com/o/r", None,
                             {"ecosystem": "npm", "package": "foo"})
    aids = advisory_identities("npm", "foo", None, ["https://github.com/o/r"])
    assert sids & aids == {"repo:github.com/o/r", "pkg:npm/foo"}
    # no fuzzy: different repo does NOT match
    assert server_identities("https://github.com/o/r2", None) & \
        advisory_identities("npm", None, None, ["https://github.com/o/r"]) == set()
    print("PASS")
