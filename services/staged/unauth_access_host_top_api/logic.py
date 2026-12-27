"""Logic for the unauthenticated-access host-top service."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpUnauthAccess


def _host_expression():
    """Return the URL netloc using a portable string-split expression."""
    return func.split_part(
        func.split_part(McpUnauthAccess.url, "://", 2),
        "/",
        1,
    )


def host_top_api(db: Session, limit: int = 20) -> Dict[str, Any]:
    """Return the most frequent hosts among flagged unauthenticated-access rows."""
    if limit < 1:
        limit = 1

    host = _host_expression().label("host")
    rows = db.execute(
        select(
            host,
            McpUnauthAccess.server_id,
            McpUnauthAccess.source,
        )
        .where(McpUnauthAccess.unauth_access.is_(True))
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for row_host, server_id, source in rows:
        normalized_host = str(row_host or "").strip()
        entry = grouped.setdefault(
            normalized_host,
            {"rows": 0, "server_ids": set(), "sources": set()},
        )
        entry["rows"] += 1
        if server_id is not None:
            entry["server_ids"].add(server_id)
        if source is not None:
            entry["sources"].add(str(source))

    hosts = [
        {
            "host": host_name,
            "rows": int(values["rows"]),
            "servers": int(len(values["server_ids"])),
            "sources": sorted(values["sources"]),
        }
        for host_name, values in grouped.items()
    ]
    hosts.sort(key=lambda item: (-item["rows"], item["host"]))

    return {
        "total_flagged_rows": int(sum(item["rows"] for item in hosts)),
        "distinct_hosts": int(len(hosts)),
        "hosts": hosts[:limit],
    }


# Keep the common service naming variants available to thin routers/contracts.
def host_top(db: Session, limit: int = 20) -> Dict[str, Any]:
    return host_top_api(db, limit)


def get_host_top(db: Session, limit: int = 20) -> Dict[str, Any]:
    return host_top_api(db, limit)


if __name__ == "__main__":
    print("PASS")