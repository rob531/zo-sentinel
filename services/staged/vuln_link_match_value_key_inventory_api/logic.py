"""Logic for inventorying concrete vulnerability-link match values."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def load_match_value_rows(db: Session) -> List[dict]:
    """Load the vulnerability-link fields used to build the inventory."""
    statement = select(
        VulnLink.id,
        VulnLink.server_id,
        VulnLink.match_basis,
        VulnLink.match_value,
        VulnLink.match_confidence,
    ).order_by(VulnLink.id)
    return [dict(row._mapping) for row in db.execute(statement).all()]


def inventory_match_values(rows: list[dict]) -> dict:
    """Summarize link counts and concrete match values by match basis."""
    links_by_basis: Counter[str] = Counter()
    values_by_basis: Dict[str, Counter[str]] = defaultdict(Counter)
    distinct_values: set[str] = set()
    blank_value_links = 0

    for row in rows:
        basis = str(row.get("match_basis") or "unknown")
        links_by_basis[basis] += 1

        raw_value = row.get("match_value")
        if raw_value is None or not str(raw_value).strip():
            blank_value_links += 1
            continue

        value = str(raw_value)
        values_by_basis[basis][value] += 1
        distinct_values.add(value)

    by_basis = []
    for basis in sorted(links_by_basis):
        value_counts = values_by_basis[basis]
        top_values = [
            {"value": value, "links": links}
            for value, links in sorted(
                value_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]
        by_basis.append(
            {
                "match_basis": basis,
                "links": links_by_basis[basis],
                "distinct_values": len(value_counts),
                "top_values": top_values,
            }
        )

    return {
        "total_links": sum(links_by_basis.values()),
        "distinct_match_values": len(distinct_values),
        "by_basis": by_basis,
        "blank_value_links": blank_value_links,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


if __name__ == "__main__":
    test_rows = [
        {
            "id": 1,
            "server_id": 1,
            "match_basis": "cve",
            "match_value": "CVE-2024-0001",
            "match_confidence": 1.0,
        },
        {
            "id": 2,
            "server_id": 1,
            "match_basis": "cve",
            "match_value": "CVE-2024-0001",
            "match_confidence": 1.0,
        },
        {
            "id": 3,
            "server_id": 2,
            "match_basis": "cve",
            "match_value": "CVE-2024-0002",
            "match_confidence": 0.9,
        },
        {
            "id": 4,
            "server_id": 2,
            "match_basis": "package",
            "match_value": "example-package",
            "match_confidence": 0.8,
        },
        {
            "id": 5,
            "server_id": 3,
            "match_basis": "package",
            "match_value": "",
            "match_confidence": 0.5,
        },
    ]
    result = inventory_match_values(test_rows)
    assert result["total_links"] == 5
    assert len(result["by_basis"]) == 2
    cve = next(item for item in result["by_basis"] if item["match_basis"] == "cve")
    assert cve["links"] == 3
    assert cve["distinct_values"] == 2
    assert result["blank_value_links"] == 1
    print("PASS")