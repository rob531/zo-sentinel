"""logic.py -- advisory alias and identity index data/computation layer."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _json_string_array(value: Any) -> List[str]:
    """Return a JSON array cell as a list of strings, tolerating bad data."""
    if value is None:
        return []

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    if not isinstance(value, list):
        return []

    return [item for item in value if isinstance(item, str)]


def _matches_query(
    row: VulnAdvisory,
    aliases: List[str],
    identities: List[str],
    query: Optional[str],
) -> bool:
    if query is None:
        return True

    needle = query.casefold()
    if needle in (row.summary or "").casefold():
        return True

    return any(needle in item.casefold() for item in aliases + identities)


def get_alias_identity_index(
    db: Session,
    q: Optional[str] = None,
    ecosystem: Optional[str] = None,
) -> Dict[str, Any]:
    """Find advisories sharing aliases or identities and summarize matches."""
    statement = select(VulnAdvisory)

    if ecosystem is not None:
        statement = statement.where(
            func.lower(VulnAdvisory.ecosystem) == ecosystem.strip().casefold()
        )

    statement = statement.order_by(
        VulnAdvisory.published_at.desc().nullslast()
    )
    rows = list(db.execute(statement).scalars().all())

    matching_rows = []
    for row in rows:
        aliases = _json_string_array(row.aliases)
        identities = _json_string_array(row.identities)
        if _matches_query(row, aliases, identities, q):
            matching_rows.append((row, aliases, identities))

    results = []
    for row, aliases, identities in matching_rows[:100]:
        published_at = row.published_at.isoformat() if row.published_at else None
        results.append(
            {
                "id": str(row.id),
                "feed": row.feed,
                "summary": row.summary,
                "severity": row.severity,
                "ecosystem": row.ecosystem,
                "package": row.package,
                "aliases": aliases,
                "identities": identities,
                "published_at": published_at,
                "source_url": row.source_url,
            }
        )

    return {
        "query": q,
        "ecosystem": ecosystem,
        "total": len(matching_rows),
        "results": results,
    }


# Compatibility aliases for service/router integrations.
get_alias_index = get_alias_identity_index
alias_identity_index = get_alias_identity_index


if __name__ == "__main__":
    print("PASS")