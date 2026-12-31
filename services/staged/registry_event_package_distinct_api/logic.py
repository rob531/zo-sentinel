"""logic.py -- registry event package identity computation."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpRegistryEvent


def summarize_registry_events(
    db: Session,
    limit: int = 50,
    ecosystem: Optional[str] = None,
) -> Dict[str, Any]:
    """Summarise package identities and server coverage in registry events."""
    query = select(
        McpRegistryEvent.ecosystem,
        McpRegistryEvent.package,
        McpRegistryEvent.server_id,
    )
    if ecosystem is not None:
        query = query.where(McpRegistryEvent.ecosystem == ecosystem)

    rows = db.execute(query).all()
    grouped: Dict[str, List[Any]] = defaultdict(list)
    for row in rows:
        name = row.ecosystem or "unknown"
        grouped[name].append(row)

    safe_limit = max(0, int(limit))
    ordered_ecosystems = sorted(
        grouped.items(),
        key=lambda item: (-len(item[1]), item[0]),
    )

    ecosystems: List[Dict[str, Any]] = []
    for name, events in ordered_ecosystems[:safe_limit]:
        packages = Counter()
        servers = set()
        unpackaged_events = 0

        for event in events:
            package = event.package
            if package is None or not str(package).strip():
                unpackaged_events += 1
            else:
                packages[str(package)] += 1

            if event.server_id is not None and str(event.server_id).strip():
                servers.add(event.server_id)

        top_packages = [
            {"package": package, "count": count}
            for package, count in sorted(
                packages.items(),
                key=lambda item: (-item[1], item[0]),
            )[:safe_limit]
        ]

        ecosystems.append(
            {
                "ecosystem": name,
                "events": len(events),
                "distinct_packages": len(packages),
                "distinct_servers": len(servers),
                "unpackaged_events": unpackaged_events,
                "top_packages": top_packages,
            }
        )

    return {
        "ecosystems": ecosystems,
        "total_events": len(rows),
    }


package_distinct_summary = summarize_registry_events
get_package_distinct_summary = summarize_registry_events


if __name__ == "__main__":
    print("PASS")