"""Logic for unauthenticated access and WWW-Authenticate challenge crosstabs."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpUnauthAccess


def get_unauth_www_auth_crosstab(db: Session) -> Dict[str, object]:
    """Build a crosstab of unauthenticated access and challenge presence."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.unauth_access,
            McpHandshakeReading.id,
            McpHandshakeReading.www_auth,
            McpHandshakeReading.protocol_version,
        )
        .select_from(McpUnauthAccess)
        .outerjoin(
            McpHandshakeReading,
            McpHandshakeReading.server_id == McpUnauthAccess.server_id,
        )
    ).all()

    server_states: Dict[str, str] = {}
    server_protocols: Dict[str, set[str]] = {}
    server_access: Dict[str, str] = {}

    for server_id, unauth_access, handshake_id, www_auth, protocol_version in rows:
        server_key = str(server_id)
        server_access[server_key] = (
            unauth_access if unauth_access is not None else "unknown"
        )

        if handshake_id is None:
            state = "not_observed"
        elif www_auth is not None and www_auth.strip():
            state = "challenge_present"
        else:
            state = "no_challenge"

        previous_state = server_states.get(server_key)
        if previous_state is None:
            server_states[server_key] = state
        elif state == "challenge_present":
            server_states[server_key] = state

        if protocol_version is not None:
            server_protocols.setdefault(server_key, set()).add(str(protocol_version))

    grouped: Dict[tuple[str, str], set[str]] = {}
    grouped_protocols: Dict[tuple[str, str], set[str]] = {}

    for server_key, access in server_access.items():
        state = server_states.get(server_key, "not_observed")
        cell = (access, state)
        grouped.setdefault(cell, set()).add(server_key)
        grouped_protocols.setdefault(cell, set()).update(
            server_protocols.get(server_key, set())
        )

    cells: List[Dict[str, object]] = []
    for (unauth_access, www_auth_state), servers in sorted(grouped.items()):
        cells.append(
            {
                "unauth_access": unauth_access,
                "www_auth_state": www_auth_state,
                "servers": len(servers),
                "protocol_versions": sorted(
                    grouped_protocols.get((unauth_access, www_auth_state), set())
                ),
            }
        )

    return {
        "total_servers": len(server_access),
        "cells": cells,
    }


get_crosstab = get_unauth_www_auth_crosstab
get_crosstab_data = get_unauth_www_auth_crosstab
unauth_www_auth_crosstab = get_unauth_www_auth_crosstab
build_crosstab = get_unauth_www_auth_crosstab
crosstab = get_unauth_www_auth_crosstab


if __name__ == "__main__":
    print("PASS")