"""logic.py -- shared-dependency ground for the 'shared_dependency_api' service.

One concern, one file: the computation layer behind POST /api/shared-ground.
It reads the REAL data layer (app.db session + app.models ORM classes); there
is no inline/stub model and no in-memory store outside the __main__ self-test.

Model names are FIXED by docs/SCHEMA_TRUTH.md: McpServerRegistry,
McpToolListSnapshot, McpHandshakeReading, McpRegistryEvent, McpUnauthAccess
(and Org / User) are the only app.models classes that resolve. Anything else
-- MCPAxisScores, VulnAdvisories, app.db.StaticPool, app.dependency_overrides --
does not exist and is never invented here.

Read-only by contract: this module never writes a table and never changes a
rating or a tier. Absence of an input is a finding (UNKNOWN), never a blank:
a server with no tool-list snapshot has an UNKNOWN tool list (not zero
tools), and a handshake row with a NULL tool_count means "no anonymous
answer", also UNKNOWN.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app import rating_view
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpServerRegistry,
    McpToolListSnapshot,
    McpUnauthAccess,
)

__all__ = ["get_shared_dependency"]

REGISTRY_EVENT_SCOPE = (
    "mcp_registry_events holds one latest version per registry name as read on "
    "2026-12-23; it is not a publish history, so no earlier version and no "
    "event sequence can be inferred from it."
)

_MAX_CANDIDATES = 50

_AUTH_SCHEMES = (
    "bearer",
    "basic",
    "digest",
    "negotiate",
    "ntlm",
    "oauth",
    "oidc",
    "saml",
    "scram",
    "apikey",
)

_VENDOR_HINTS = (
    "google",
    "github",
    "gitlab",
    "microsoft",
    "azure",
    "okta",
    "auth0",
    "keycloak",
    "facebook",
    "apple",
    "amazon",
    "aws",
    "atlassian",
    "slack",
    "onelogin",
    "pingidentity",
    "duo",
)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _norm_list(values: Optional[Sequence[Any]]) -> List[str]:
    """De-duplicate a user supplied list of strings, preserving order."""
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    out: List[str] = []
    seen: Set[str] = set()
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _host_of(raw: Optional[str]) -> Optional[str]:
    """Best-effort hostname extraction from a URL, host:port or bare host."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "://" in text:
        parts = urlsplit(text)
        host = (parts.hostname or "").strip().lower()
        return host or None
    text = text.split("/")[0].split("?")[0].strip().lower()
    if not text:
        return None
    if text.startswith("["):
        return text
    if text.count(":") == 1:
        text = text.split(":")[0]
    return text or None


def _is_ip(host: Optional[str]) -> bool:
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _float_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _providers_from_www_auth(www_auth: Optional[str]) -> List[str]:
    """Extract sign-in provider tokens from a WWW-Authenticate header."""
    if not www_auth:
        return []
    text = str(www_auth)
    low = text.lower()
    tokens: List[str] = []
    for realm in re.findall(r'realm\s*=\s*"?([^",]+)"?', text, re.I):
        host = _host_of(realm)
        token = host or realm.strip().lower()
        if token:
            tokens.append(token)
    for issuer in re.findall(r'issuer\s*=\s*"?([^",\s]+)"?', text, re.I):
        host = _host_of(issuer)
        token = host or issuer.strip().lower()
        if token:
            tokens.append(token)
    for vendor in _VENDOR_HINTS:
        if vendor in low:
            tokens.append(vendor)
    out: List[str] = []
    seen: Set[str] = set()
    for token in tokens:
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(token.lower())
    return out


def _schemes_from_www_auth(www_auth: Optional[str]) -> List[str]:
    if not www_auth:
        return []
    head = str(www_auth).strip().split()
    if not head:
        return []
    scheme = head[0].strip().lower()
    return [scheme] if scheme else []


def _host_matches(observed: str, posted: str) -> bool:
    observed = (observed or "").lower()
    posted = (posted or "").lower()
    if not observed or not posted:
        return False
    return observed == posted or observed.endswith("." + posted)


# --------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------
def get_shared_dependency(
    session: Session,
    servers: Optional[Sequence[Any]] = None,
    shared_hosts: Optional[Sequence[Any]] = None,
    sign_in_providers: Optional[Sequence[Any]] = None,
    addresses: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Compute the shared ground a single outage or compromise would touch.

    Args:
        session: app.db SQLAlchemy session (read-only use here).
        servers: posted server ids or names to relate to one another.
        shared_hosts: posted host names believed to be shared.
        sign_in_providers: posted sign-in / identity providers.
        addresses: posted IP addresses.

    Returns:
        A plain dict: the resolved servers, the shared ground (hosts,
        addresses, sign-in providers, tools), the findings and the UNKNOWNs.
    """
    posted_servers = _norm_list(servers)
    posted_hosts = _norm_list(shared_hosts)
    posted_providers = _norm_list(sign_in_providers)
    posted_addresses = _norm_list(addresses)

    findings: List[Dict[str, Any]] = []
    unknowns: List[Dict[str, Any]] = []

    def add_finding(code: str, severity: str, statement: str, **extra: Any) -> None:
        entry: Dict[str, Any] = {
            "code": code,
            "severity": severity,
            "statement": statement,
            "servers": extra.pop("servers", []),
            "evidence": extra.pop("evidence", {}),
        }
        entry.update(extra)
        findings.append(entry)

    def add_unknown(code: str, statement: str, **extra: Any) -> None:
        entry: Dict[str, Any] = {"code": code, "statement": statement}
        entry.update(extra)
        unknowns.append(entry)
        add_finding(code, "unknown", statement, **extra)

    if not posted_servers:
        add_unknown(
            "NO_SERVERS_SUPPLIED",
            "No servers were posted: the shared ground is UNKNOWN, not empty.",
        )

    # ---- resolve posted servers against the real registry ----------------
    registry_by_token: Dict[str, Any] = {}
    unresolved: List[str] = []
    ambiguous: Dict[str, List[str]] = {}
    if posted_servers:
        lowered = [token.lower() for token in posted_servers]
        rows = session.execute(
            select(McpServerRegistry).where(
                or_(
                    McpServerRegistry.server_id.in_(posted_servers),
                    func.lower(McpServerRegistry.server_id).in_(lowered),
                    func.lower(McpServerRegistry.name).in_(lowered),
                )
            )
        ).scalars().all()
        by_id = {row.server_id: row for row in rows}
        by_lower_id: Dict[str, Set[str]] = {}
        by_lower_name: Dict[str, Set[str]] = {}
        for row in rows:
            by_lower_id.setdefault((row.server_id or "").lower(), set()).add(row.server_id)
            by_lower_name.setdefault((row.name or "").lower(), set()).add(row.server_id)
        for token in posted_servers:
            if token in by_id:
                candidates = {token}
            else:
                candidates = (
                    by_lower_id.get(token.lower()) or by_lower_name.get(token.lower()) or set()
                )
            if 1 < len(candidates) <= _MAX_CANDIDATES:
                # Listings of one server resolve to its main listing when that one matched too.
                mains = {rating_view.pool_safe_canonical(session, sid) for sid in candidates}
                if len(mains) == 1 and mains <= candidates:
                    candidates = mains
            if len(candidates) == 1:
                registry_by_token[token] = by_id[next(iter(candidates))]
            else:
                unresolved.append(token)
                if candidates:
                    ambiguous[token] = sorted(candidates)

    for token, candidate_ids in ambiguous.items():
        add_unknown(
            "AMBIGUOUS_SERVER",
            token
            + " matches "
            + str(len(candidate_ids))
            + " listings: post a server_id to say which one is meant.",
            servers=[token],
            evidence={
                "candidate_ids": candidate_ids[:_MAX_CANDIDATES],
                "candidate_count": len(candidate_ids),
            },
        )

    not_found = [token for token in unresolved if token not in ambiguous]
    if not_found:
        add_unknown(
            "UNKNOWN_SERVER",
            "Posted server(s) not present in mcp_server_registry: "
            + ", ".join(not_found)
            + " -- their shared ground is UNKNOWN.",
            servers=not_found,
        )

    resolved_ids: List[str] = sorted({row.server_id for row in registry_by_token.values()})

    # ---- evidence for the resolved servers -------------------------------
    snapshots: Dict[str, List[McpToolListSnapshot]] = {}
    handshakes: Dict[str, List[McpHandshakeReading]] = {}
    registry_events: Dict[str, List[McpRegistryEvent]] = {}
    unauth: Dict[str, List[McpUnauthAccess]] = {}

    if resolved_ids:
        snapshot_rows = session.execute(
            select(McpToolListSnapshot).where(
                McpToolListSnapshot.server_id.in_(resolved_ids)
            )
        ).scalars().all()
        for row in snapshot_rows:
            snapshots.setdefault(row.server_id, []).append(row)

        handshake_rows = session.execute(
            select(McpHandshakeReading).where(
                McpHandshakeReading.server_id.in_(resolved_ids)
            )
        ).scalars().all()
        for row in handshake_rows:
            handshakes.setdefault(row.server_id, []).append(row)

        event_rows = session.execute(
            select(McpRegistryEvent).where(
                McpRegistryEvent.server_id.in_(resolved_ids)
            )
        ).scalars().all()
        for row in event_rows:
            registry_events.setdefault(row.server_id, []).append(row)

        unauth_rows = session.execute(
            select(McpUnauthAccess).where(
                McpUnauthAccess.server_id.in_(resolved_ids)
            )
        ).scalars().all()
        for row in unauth_rows:
            unauth.setdefault(row.server_id, []).append(row)

    # ---- host / address / provider links ---------------------------------
    host_links: Dict[str, Dict[str, Set[str]]] = {}
    address_links: Dict[str, Dict[str, Set[str]]] = {}
    provider_links: Dict[str, Dict[str, Set[str]]] = {}
    provider_schemes: Dict[str, Dict[str, Set[str]]] = {}

    def link_host(host: Optional[str], server_id: str, source: str) -> None:
        if not host:
            return
        bucket = host_links.setdefault(host, {})
        bucket.setdefault(server_id, set()).add(source)
        if _is_ip(host):
            addr_bucket = address_links.setdefault(host, {})
            addr_bucket.setdefault(server_id, set()).add(source)

    for token, row in registry_by_token.items():
        server_id = row.server_id
        link_host(_host_of(row.url), server_id, "mcp_server_registry.url")
        for access in unauth.get(server_id, []):
            link_host(_host_of(access.url), server_id, "mcp_unauth_access.url")
        for event in registry_events.get(server_id, []):
            link_host(_host_of(event.remote_host), server_id, "mcp_registry_events.remote_host")

    for server_id, readings in handshakes.items():
        for reading in readings:
            for provider in _providers_from_www_auth(reading.www_auth):
                bucket = provider_links.setdefault(provider, {})
                bucket.setdefault(server_id, set()).add("mcp_handshake_readings.www_auth")
            for scheme in _schemes_from_www_auth(reading.www_auth):
                bucket = provider_schemes.setdefault(scheme, {})
                bucket.setdefault(server_id, set()).add("mcp_handshake_readings.www_auth")

    # ---- tool lists ------------------------------------------------------
    latest_snapshot: Dict[str, McpToolListSnapshot] = {}
    latest_read_date: Dict[str, str] = {}
    tools_by_server: Dict[str, List[Dict[str, Any]]] = {}
    read_dates_by_server: Dict[str, List[str]] = {}
    tool_sha_links: Dict[str, Set[str]] = {}
    tool_name_links: Dict[str, Set[str]] = {}

    for server_id, rows in snapshots.items():
        dates = sorted({row.read_date for row in rows if row.read_date})
        read_dates_by_server[server_id] = dates
        if not dates:
            continue
        newest = dates[-1]
        latest_read_date[server_id] = newest
        newest_rows = [row for row in rows if row.read_date == newest]
        newest_rows.sort(key=lambda r: (r.tool_name or "", r.id or 0))
        tools_by_server[server_id] = [
            {
                "tool_name": row.tool_name,
                "title": row.title,
                "description": row.description,
                "param_names": row.param_names,
                "annotations": row.annotations,
                "tool_sha256": row.tool_sha256,
                "source": row.source,
                "observed_at": _iso(row.observed_at),
            }
            for row in newest_rows
        ]
        for row in newest_rows:
            if row.tool_sha256:
                tool_sha_links.setdefault(row.tool_sha256, set()).add(server_id)
            if row.tool_name:
                tool_name_links.setdefault(row.tool_name.lower(), set()).add(server_id)

    latest_handshake: Dict[str, McpHandshakeReading] = {}
    for server_id, rows in handshakes.items():
        dated = [row for row in rows if row.read_date]
        if dated:
            newest = max(row.read_date for row in dated)
            for row in dated:
                if row.read_date == newest:
                    latest_handshake[server_id] = row
                    break

    # A rating shows here only where the server's public page shows one: neither the listing nor
    # the listing that answers for it may be withheld.
    withheld_ids: Set[str] = {
        server_id
        for server_id in resolved_ids
        if any(
            rating_view.tier_hidden(session, answering)
            for answering in {server_id, rating_view.pool_safe_canonical(session, server_id)}
        )
    }

    # A second listing of a server shows its main listing's rating on its page, so it does here
    # too: the stored rating of a duplicate is its own, and may differ (or read UNRATED while the
    # main listing carries a warning). rating_view.pool_safe_canonical is the id the page answers for.
    answering_id: Dict[str, str] = {
        server_id: rating_view.pool_safe_canonical(session, server_id) for server_id in resolved_ids
    }
    other_ids = sorted({a for s, a in answering_id.items() if a and a != s})
    answering_rows: Dict[str, Any] = {}
    if other_ids:
        answering_rows = {
            r.server_id: r
            for r in session.execute(
                select(McpServerRegistry).where(McpServerRegistry.server_id.in_(other_ids))
            ).scalars()
        }

    # ---- per server view --------------------------------------------------
    server_views: List[Dict[str, Any]] = []
    for token, row in registry_by_token.items():
        server_id = row.server_id
        hosts = sorted(
            host
            for host, by_server in host_links.items()
            if server_id in by_server
        )
        addresses_for_server = sorted(
            addr
            for addr, by_server in address_links.items()
            if server_id in by_server
        )
        providers_for_server = sorted(
            provider
            for provider, by_server in provider_links.items()
            if server_id in by_server
        )
        snapshot_present = server_id in snapshots
        handshake = latest_handshake.get(server_id)
        tool_count_known = bool(handshake and handshake.tool_count is not None)
        withheld = server_id in withheld_ids
        rated = answering_rows.get(answering_id.get(server_id) or "", row)
        server_views.append(
            {
                "posted_as": token,
                "server_id": server_id,
                "name": row.name,
                "url": row.url,
                "tier_withheld": withheld,
                # The listing whose rating this is, when it is not the posted one.
                "rating_from": rated.server_id if rated is not row else None,
                "risk_tier": None if withheld else rated.risk_tier or "unknown",
                "verdict": None if withheld else rated.verdict,
                "verdict_reasoning": None if withheld else rated.verdict_reasoning,
                "trust_score": None if withheld else _float_or_none(rated.trust_score),
                "confidence": None if withheld else _float_or_none(rated.confidence),
                "hosts": hosts,
                "addresses": addresses_for_server,
                "sign_in_providers": providers_for_server,
                "tool_list": {
                    "known": snapshot_present,
                    "read_date": latest_read_date.get(server_id),
                    "read_dates": read_dates_by_server.get(server_id, []),
                    "tool_count": len(tools_by_server.get(server_id, []))
                    if snapshot_present
                    else None,
                    "tool_count_known": snapshot_present,
                    "tools": tools_by_server.get(server_id, []),
                },
                "handshake": {
                    "known": handshake is not None,
                    "read_date": handshake.read_date if handshake else None,
                    "init_status": handshake.init_status if handshake else None,
                    "tools_status": handshake.tools_status if handshake else None,
                    "protocol_version": handshake.protocol_version if handshake else None,
                    "server_name": handshake.server_name if handshake else None,
                    "server_version": handshake.server_version if handshake else None,
                    "tool_count": handshake.tool_count if handshake else None,
                    "tool_count_known": tool_count_known,
                    "tools_sha256": handshake.tools_sha256 if handshake else None,
                    "www_auth": handshake.www_auth if handshake else None,
                },
                "registry_events": [
                    {
                        "registry_name": event.registry_name,
                        "version": event.version,
                        "registry_type": event.registry_type,
                        "ecosystem": event.ecosystem,
                        "package": event.package,
                        "remote_host": event.remote_host,
                        "remote_path": event.remote_path,
                        "published_at": _iso(event.published_at),
                        "observed_at": _iso(event.observed_at),
                    }
                    for event in registry_events.get(server_id, [])
                ],
            }
        )

    server_views.sort(key=lambda view: view["server_id"])

    # ---- UNKNOWNs that depend on missing evidence ------------------------
    for view in server_views:
        server_id = view["server_id"]
        if not view["tool_list"]["known"]:
            add_unknown(
                "UNKNOWN_TOOL_LIST",
                "No mcp_tool_list_snapshots row for "
                + server_id
                + ": the anonymous tool list is UNKNOWN, not zero tools.",
                servers=[server_id],
            )
        handshake = view["handshake"]
        if not handshake["known"]:
            add_unknown(
                "UNKNOWN_HANDSHAKE",
                "No mcp_handshake_readings row for "
                + server_id
                + ": the handshake outcome is UNKNOWN.",
                servers=[server_id],
            )
        elif not handshake["tool_count_known"]:
            add_unknown(
                "UNKNOWN_TOOL_COUNT",
                "Handshake for "
                + server_id
                + " has a NULL tool_count: no anonymous answer was given, so the "
                "tool count is UNKNOWN, not zero.",
                servers=[server_id],
            )
        if not view["sign_in_providers"]:
            add_unknown(
                "UNKNOWN_SIGN_IN_PROVIDER",
                "No WWW-Authenticate realm/issuer for "
                + server_id
                + ": the sign-in provider is UNKNOWN.",
                servers=[server_id],
            )

    # ---- shared ground ----------------------------------------------------
    shared_hosts_out: List[Dict[str, Any]] = []
    for host, by_server in sorted(host_links.items()):
        touched = sorted(by_server)
        sources = sorted({src for srcs in by_server.values() for src in srcs})
        entry = {
            "host": host,
            "servers": touched,
            "sources": sources,
            "shared": len(touched) > 1,
            "multi_source": any(len(srcs) > 1 for srcs in by_server.values()),
            "is_address": _is_ip(host),
        }
        shared_hosts_out.append(entry)
        if len(touched) > 1:
            add_finding(
                "SHARED_HOST",
                "high",
                "Host " + host + " is touched by " + str(len(touched)) + " servers.",
                servers=touched,
                evidence={"sources": sources},
            )

    shared_addresses_out: List[Dict[str, Any]] = []
    for address, by_server in sorted(address_links.items()):
        touched = sorted(by_server)
        shared_addresses_out.append(
            {
                "address": address,
                "servers": touched,
                "shared": len(touched) > 1,
            }
        )
        if len(touched) > 1:
            add_finding(
                "SHARED_ADDRESS",
                "high",
                "Address " + address + " is touched by " + str(len(touched)) + " servers.",
                servers=touched,
            )

    shared_providers_out: List[Dict[str, Any]] = []
    for provider, by_server in sorted(provider_links.items()):
        touched = sorted(by_server)
        schemes = sorted(
            {
                scheme
                for scheme, by_scheme in provider_schemes.items()
                if touched and set(by_scheme) & set(touched)
            }
        )
        shared_providers_out.append(
            {
                "provider": provider,
                "servers": touched,
                "schemes": schemes,
                "shared": len(touched) > 1,
            }
        )
        if len(touched) > 1:
            add_finding(
                "SHARED_SIGN_IN_PROVIDER",
                "high",
                "Sign-in provider " + provider + " fronts " + str(len(touched)) + " servers.",
                servers=touched,
                evidence={"schemes": schemes},
            )

    shared_tools_out: List[Dict[str, Any]] = []
    for sha, servers in sorted(tool_sha_links.items()):
        if len(servers) > 1:
            shared_tools_out.append({"tool_sha256": sha, "servers": sorted(servers)})
            add_finding(
                "SHARED_TOOL",
                "medium",
                "Tool hash " + sha + " is published by " + str(len(servers)) + " servers.",
                servers=sorted(servers),
            )
    for name, servers in sorted(tool_name_links.items()):
        if len(servers) > 1:
            shared_tools_out.append({"tool_name": name, "servers": sorted(servers)})
            add_finding(
                "SHARED_TOOL_NAME",
                "medium",
                "Tool name " + name + " is exposed by " + str(len(servers)) + " servers.",
                servers=sorted(servers),
            )

    # ---- posted inputs that were never observed ---------------------------
    matched_hosts: List[str] = []
    for posted in posted_hosts:
        matches = [
            host
            for host in host_links
            if _host_matches(host, posted) or _host_matches(posted, host)
        ]
        if matches:
            matched_hosts.append(posted)
            add_finding(
                "POSTED_HOST_CONFIRMED",
                "info",
                "Posted shared host " + posted + " is observed on "
                + str(len({sid for host in matches for sid in host_links[host]}))
                + " server(s).",
                servers=sorted(
                    {sid for host in matches for sid in host_links[host]}
                ),
                evidence={"observed_hosts": sorted(matches)},
            )
        else:
            add_unknown(
                "UNKNOWN_POSTED_HOST",
                "Posted shared host " + posted + " was not observed for any posted server: UNKNOWN.",
            )

    matched_addresses: List[str] = []
    for posted in posted_addresses:
        key = (posted or "").strip().lower()
        if key in address_links:
            matched_addresses.append(posted)
            add_finding(
                "POSTED_ADDRESS_CONFIRMED",
                "info",
                "Posted address " + posted + " is observed on "
                + str(len(address_links[key])) + " server(s).",
                servers=sorted(address_links[key]),
            )
        else:
            add_unknown(
                "UNKNOWN_POSTED_ADDRESS",
                "Posted address " + posted + " was not observed for any posted server: UNKNOWN.",
            )

    matched_providers: List[str] = []
    for posted in posted_providers:
        key = (posted or "").strip().lower()
        if key in provider_links:
            matched_providers.append(posted)
            add_finding(
                "POSTED_SIGN_IN_PROVIDER_CONFIRMED",
                "info",
                "Posted sign-in provider " + posted + " fronts "
                + str(len(provider_links[key])) + " server(s).",
                servers=sorted(provider_links[key]),
            )
        else:
            add_unknown(
                "UNKNOWN_POSTED_SIGN_IN_PROVIDER",
                "Posted sign-in provider " + posted + " was not observed for any posted server: UNKNOWN.",
            )

    # ---- tier blast radius ------------------------------------------------
    rated_views = [view for view in server_views if not view["tier_withheld"]]
    tiers = sorted({view["risk_tier"] for view in rated_views})
    if len(tiers) > 1:
        add_finding(
            "MIXED_RISK_TIER",
            "medium",
            "Posted servers span risk tiers (" + ", ".join(tiers) + "): one compromise "
            "reaches both ends of the estate.",
            servers=[view["server_id"] for view in rated_views],
            evidence={"tiers": tiers},
        )

    # ---- registry scope caveat --------------------------------------------
    add_finding(
        "REGISTRY_EVENT_SCOPE",
        "info",
        REGISTRY_EVENT_SCOPE,
        servers=[],
        evidence={"table": "mcp_registry_events"},
    )

    counts = {
        "servers_posted": len(posted_servers),
        "servers_resolved": len(resolved_ids),
        "servers_unresolved": len(unresolved),
        "hosts_observed": len(shared_hosts_out),
        "addresses_observed": len(shared_addresses_out),
        "sign_in_providers_observed": len(shared_providers_out),
        "shared_hosts": sum(1 for entry in shared_hosts_out if entry["shared"]),
        "shared_addresses": sum(1 for entry in shared_addresses_out if entry["shared"]),
        "shared_sign_in_providers": sum(
            1 for entry in shared_providers_out if entry["shared"]
        ),
        "shared_tools": len(shared_tools_out),
        "findings": len(findings),
        "unknowns": len(unknowns),
    }

    summary = (
        "{resolved}/{posted} posted server(s) resolved; {hosts} shared host(s), "
        "{addresses} shared address(es), {providers} shared sign-in provider(s), "
        "{tools} shared tool(s); {findings} finding(s), {unknowns} UNKNOWN(s)."
    ).format(
        resolved=counts["servers_resolved"],
        posted=counts["servers_posted"],
        hosts=counts["shared_hosts"],
        addresses=counts["shared_addresses"],
        providers=counts["shared_sign_in_providers"],
        tools=counts["shared_tools"],
        findings=counts["findings"],
        unknowns=counts["unknowns"],
    )

    return {
        "service": "shared_dependency_api",
        "question": "what one outage or compromise would touch together",
        "inputs": {
            "servers": posted_servers,
            "shared_hosts": posted_hosts,
            "sign_in_providers": posted_providers,
            "addresses": posted_addresses,
        },
        "inputs_observed": {
            "shared_hosts": matched_hosts,
            "sign_in_providers": matched_providers,
            "addresses": matched_addresses,
        },
        "servers": server_views,
        "unresolved_servers": unresolved,
        "shared_ground": {
            "servers": resolved_ids,
            "hosts": shared_hosts_out,
            "addresses": shared_addresses_out,
            "sign_in_providers": shared_providers_out,
            "tools": shared_tools_out,
        },
        "findings": findings,
        "unknowns": unknowns,
        "counts": counts,
        "scope_note": REGISTRY_EVENT_SCOPE,
        "summary": summary,
    }


# --------------------------------------------------------------------------
# __main__ self-test (local in-memory app ONLY here)
# --------------------------------------------------------------------------
def _self_test() -> None:
    from fastapi import Body, Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    try:
        from sqlalchemy.dialects.postgresql import ARRAY, JSONB
        from sqlalchemy.ext.compiler import compiles

        @compiles(JSONB, "sqlite")
        def _jsonb_sqlite(type_, compiler, **kw):  # pragma: no cover - sqlite DDL shim
            return "JSON"

        @compiles(ARRAY, "sqlite")
        def _array_sqlite(type_, compiler, **kw):  # pragma: no cover - sqlite DDL shim
            return "JSON"
    except Exception:  # pragma: no cover - dialect not installed
        pass

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        McpServerRegistry.__table__,
        McpToolListSnapshot.__table__,
        McpHandshakeReading.__table__,
        McpRegistryEvent.__table__,
        McpUnauthAccess.__table__,
    ]
    McpServerRegistry.metadata.create_all(engine, tables=tables)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    seed = local_session()
    now = datetime.utcnow()

    for server_id, name, url, tier in (
        ("srv-a", "Alpha", "https://alpha.example.com/mcp", "high"),
        ("srv-b", "Beta", "https://beta.example.com/mcp", "medium"),
        ("srv-c", "Gamma", "https://gamma.example.com/mcp", "low"),
    ):
        seed.add(
            McpServerRegistry(
                server_id=server_id,
                name=name,
                url=url,
                risk_tier=tier,
                verdict="review",
                trust_score=0.5,
            )
        )

    for server_id in ("srv-a", "srv-b"):
        seed.add(
            McpToolListSnapshot(
                server_id=server_id,
                read_date="2026-12-23",
                tool_name="search",
                title="Search",
                description="shared search tool",
                tool_sha256="deadbeef",
                source="anonymous",
                observed_at=now,
            )
        )
        seed.add(
            McpHandshakeReading(
                server_id=server_id,
                read_date="2026-12-23",
                init_status="ok",
                tools_status="ok",
                tool_count=1,
                tools_sha256="deadbeef",
                www_auth='Bearer realm="https://login.acme.com"',
                source="anonymous",
                observed_at=now,
            )
        )
        seed.add(
            McpRegistryEvent(
                registry_name="acme/" + server_id,
                version="1.0.0",
                server_id=server_id,
                remote_host="10.0.0.5",
                registry_type="private",
                ecosystem="npm",
                package="pkg",
                source="registry",
                observed_at=now,
            )
        )
    seed.commit()
    seed.close()

    def override_session():
        db = local_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.dependency_overrides[get_session] = override_session

    @app.post("/api/shared-ground")
    def shared_ground(
        payload: dict = Body(...),
        db: Session = Depends(get_session),
    ):
        return get_shared_dependency(
            db,
            servers=payload.get("servers"),
            shared_hosts=payload.get("shared_hosts"),
            sign_in_providers=payload.get("sign_in_providers"),
            addresses=payload.get("addresses"),
        )

    client = TestClient(app)
    response = client.post(
        "/api/shared-ground",
        json={
            "servers": ["srv-a", "srv-b", "srv-c", "srv-missing"],
            "shared_hosts": ["example.com"],
            "sign_in_providers": ["login.acme.com"],
            "addresses": ["10.0.0.5"],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    codes = {finding["code"] for finding in data["findings"]}
    assert "SHARED_HOST" in codes, data
    assert "SHARED_ADDRESS" in codes, data
    assert "SHARED_SIGN_IN_PROVIDER" in codes, data
    assert "SHARED_TOOL" in codes, data
    assert "UNKNOWN_SERVER" in codes, data
    assert "UNKNOWN_TOOL_LIST" in codes, data
    assert data["counts"]["servers_resolved"] == 3
    assert data["counts"]["servers_unresolved"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()