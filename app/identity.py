r"""Read side of server identity (migration 0018, tools/canonical/identity_rules.py).

Every public surface resolves a server_id through here before it reads an
assessment, so one server shows one assessment however many directories list it:

  /s/{alias}            -> 301 to /s/{canonical}
  /badge/{alias}.svg    -> the canonical's badge (embeds keep working)
  /mcp get_assessment   -> the canonical's payload, with requested_server_id
  /mcp search_servers   -> results collapsed to one row per identity
  sitemap               -> aliases excluded (NOT_ALIAS_SQL)
  counts                -> per-listing count minus alias_tier_counts() / alias_tier_source_counts() (no anti-join
                           over the whole registry; computed off the request path)

Fails open to the id itself: a missing table, a missing row, a canonical that
is no longer in the registry, or a DB error resolves an id to itself, which is
exactly the behaviour before 0018.

Rollback without a deploy: drop D:\zo\runs\identity\IDENTITY_SYNC_OFF on the
tower (stops the sync repopulating) and `DELETE FROM server_identity` (the app
role may DELETE). Kill switch in the app: IDENTITY_RESOLVE=0.
"""
from __future__ import annotations

import logging
import os
from typing import Iterable

log = logging.getLogger(__name__)

# SQL predicate for "this registry row is not an alias of another listing".
# Use with the registry row's server_id column, e.g. NOT_ALIAS_SQL.format(col="r.server_id").
NOT_ALIAS_SQL = ("NOT EXISTS (SELECT 1 FROM server_identity si "
                 "WHERE si.server_id = {col} AND si.canonical_server_id <> si.server_id)")


# Alias listings by their registry tier: driven by server_identity's alias rows,
# so the registry is only probed by primary key (never scanned).
ALIAS_TIER_SQL = ("SELECT r.risk_tier, count(*) FROM server_identity si "
                  "JOIN mcp_server_registry r ON r.server_id = si.server_id "
                  "WHERE si.canonical_server_id <> si.server_id GROUP BY r.risk_tier")


def alias_tier_counts(db) -> dict:
    """{registry risk_tier (raw, may be None): alias listing count}. Empty when
    resolution is off or the table is missing/unreadable (counts fail open to
    per-listing)."""
    if not enabled():
        return {}
    return {t: int(n) for t, n in _q(db, ALIAS_TIER_SQL, {})}


# Alias listings by (registry tier, registry source) in ONE read, for surfaces that
# show a per-server total next to a per-server source list: both come from the same
# snapshot and fail open together, so the list can never sum past the total.
ALIAS_TIER_SOURCE_SQL = ("SELECT r.risk_tier, r.registry_source, count(*) FROM server_identity si "
                         "JOIN mcp_server_registry r ON r.server_id = si.server_id "
                         "WHERE si.canonical_server_id <> si.server_id "
                         "GROUP BY r.risk_tier, r.registry_source")


def alias_tier_source_counts(db) -> tuple:
    """({risk_tier: n}, {registry_source: n}) of alias listings, keys raw (may be
    None). ({}, {}) when resolution is off or the read fails (per-listing for both)."""
    if not enabled():
        return {}, {}
    by_tier: dict = {}
    by_source: dict = {}
    for t, src, n in _q(db, ALIAS_TIER_SOURCE_SQL, {}):
        by_tier[t] = by_tier.get(t, 0) + int(n)
        by_source[src] = by_source.get(src, 0) + int(n)
    return by_tier, by_source


def is_scored_tier(t) -> bool:
    return t is not None and str(t).strip().lower() != "unassessed"


def _q(db, sql: str, params: dict) -> list:
    """Run a read inside a SAVEPOINT so an error (e.g. table absent before the
    migration) cannot poison the caller's transaction."""
    from sqlalchemy import text
    try:
        with db.begin_nested():
            return list(db.execute(text(sql), params).all())
    except Exception:  # noqa: BLE001 -- fail open: identity is an overlay, never a gate
        log.info("identity lookup failed open", exc_info=True)
        return []


def enabled() -> bool:
    return os.environ.get("IDENTITY_RESOLVE", "1") != "0"


# A canonical only counts if its registry row still exists (a stale identity row
# must never send a visitor to a 404 or an empty badge).
_CANON_SQL = ("SELECT si.server_id, si.canonical_server_id, upper(coalesce(r.risk_tier, '')) "
              "FROM server_identity si JOIN mcp_server_registry r ON r.server_id = si.canonical_server_id "
              "WHERE si.server_id {pred}")


def canonical_info(db, server_id: str) -> tuple:
    """(canonical_id, canonical_has_published_tier)."""
    if not enabled():
        return server_id, False
    rows = _q(db, _CANON_SQL.format(pred="= :s"), {"s": server_id})
    if not rows or not rows[0][1]:
        return server_id, False
    return rows[0][1], rows[0][2] in ("LOW", "MEDIUM", "HIGH", "CRITICAL")


def canonical_of(db, server_id: str) -> str:
    return canonical_info(db, server_id)[0]


def canonical_map(db, server_ids: Iterable[str]) -> dict:
    ids = sorted({s for s in server_ids if s})
    if not ids:
        return {}
    m = {s: s for s in ids}
    if not enabled():
        return m
    from sqlalchemy import bindparam, text
    try:
        with db.begin_nested():
            rows = db.execute(text(_CANON_SQL.format(pred="IN :ids"))
                              .bindparams(bindparam("ids", expanding=True)), {"ids": ids}).all()
    except Exception:  # noqa: BLE001
        log.info("identity batch lookup failed open", exc_info=True)
        rows = []
    m.update({a: (c or a) for a, c, _ in rows})
    return m


def identity_ids(db, server_id: str) -> list:
    """Every listing id of the server `server_id` belongs to: its canonical first, then the
    requested id, then the canonical's other aliases (sorted). For facts keyed by listing
    (vuln_links is written per listing) so a server's page or scan sees all of them.
    Fails open to [server_id]."""
    canon = canonical_of(db, server_id)
    ids = [canon] + ([server_id] if server_id != canon else [])
    if not enabled():
        return ids
    rows = _q(db, "SELECT si.server_id FROM server_identity si "
                  "WHERE si.canonical_server_id = :c ORDER BY si.server_id", {"c": canon})
    return ids + [s for (s,) in rows if s not in ids]


def not_alias_sql(col: str) -> str:
    """NOT_ALIAS_SQL for `col`, or a no-op predicate when resolution is switched off."""
    return NOT_ALIAS_SQL.format(col=col) if enabled() else "TRUE"


def also_listed(db, canonical_id: str, limit: int = 12) -> list:
    """Other listings of the same server: [(source, url)] for the server page."""
    if not enabled():
        return []
    rows = _q(db,
              "SELECT r.registry_source, r.url FROM server_identity si "
              "JOIN mcp_server_registry r ON r.server_id = si.server_id "
              "WHERE si.canonical_server_id = :c AND si.server_id <> :c "
              "ORDER BY r.registry_source, si.server_id LIMIT :n",
              {"c": canonical_id, "n": limit})
    return [(s, u) for s, u in rows]


def package_candidates(db, canonical_id: str) -> list:
    """[(server_id, url)] of the server's other listings on npm or PyPI, for facts keyed by package page
    (the advisory files). The caller decides which links are exactly a package page."""
    if not enabled():
        return []
    rows = _q(db, "SELECT si.server_id, r.url FROM server_identity si "
                  "JOIN mcp_server_registry r ON r.server_id = si.server_id "
                  "WHERE si.canonical_server_id = :c AND si.server_id <> :c "
                  "AND (r.url LIKE '%npmjs.com/%' OR r.url LIKE '%pypi.org/%') ORDER BY si.server_id",
              {"c": canonical_id})
    return [(s, u) for s, u in rows]
