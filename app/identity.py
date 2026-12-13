"""Read side of server identity (migration 0018, tools/canonical/identity_rules.py).

Every public surface resolves a server_id through here before it reads an
assessment, so one server shows one assessment however many directories list it:

  /s/{alias}            -> 301 to /s/{canonical}
  /badge/{alias}.svg    -> the canonical's badge (embeds keep working)
  /mcp get_assessment   -> the canonical's payload, with requested_server_id
  /mcp search_servers   -> results collapsed to one row per identity
  sitemap, counts       -> aliases excluded (NOT_ALIAS_SQL)

Fails open to the id itself: a missing table, a missing row, or a DB error
resolves an id to itself, which is exactly the behaviour before 0018. Rollback
is therefore `TRUNCATE server_identity` -- no deploy needed.
"""
from __future__ import annotations

import logging
from typing import Iterable

log = logging.getLogger(__name__)

# SQL predicate for "this registry row is not an alias of another listing".
# Use with the registry row's server_id column, e.g. NOT_ALIAS_SQL.format(col="r.server_id").
NOT_ALIAS_SQL = ("NOT EXISTS (SELECT 1 FROM server_identity si "
                 "WHERE si.server_id = {col} AND si.canonical_server_id <> si.server_id)")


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


def canonical_of(db, server_id: str) -> str:
    rows = _q(db, "SELECT canonical_server_id FROM server_identity WHERE server_id = :s",
              {"s": server_id})
    c = rows[0][0] if rows else None
    return c if c else server_id


def canonical_map(db, server_ids: Iterable[str]) -> dict:
    ids = sorted({s for s in server_ids if s})
    if not ids:
        return {}
    from sqlalchemy import bindparam, text
    try:
        with db.begin_nested():
            rows = db.execute(text(
                "SELECT server_id, canonical_server_id FROM server_identity "
                "WHERE server_id IN :ids").bindparams(bindparam("ids", expanding=True)),
                {"ids": ids}).all()
    except Exception:  # noqa: BLE001
        log.info("identity batch lookup failed open", exc_info=True)
        rows = []
    m = {s: s for s in ids}
    m.update({a: (c or a) for a, c in rows})
    return m


def also_listed(db, canonical_id: str, limit: int = 12) -> list:
    """Other listings of the same server: [(source, url)] for the server page."""
    rows = _q(db,
              "SELECT r.registry_source, r.url FROM server_identity si "
              "JOIN mcp_server_registry r ON r.server_id = si.server_id "
              "WHERE si.canonical_server_id = :c AND si.server_id <> :c "
              "ORDER BY r.registry_source, si.server_id LIMIT :n",
              {"c": canonical_id, "n": limit})
    return [(s, u) for s, u in rows]
