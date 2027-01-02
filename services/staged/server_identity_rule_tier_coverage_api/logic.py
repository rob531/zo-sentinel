from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, ServerIdentity


_TIERS = ("HIGH", "MEDIUM", "LOW")


def _value(row: Any, name: str, index: int, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(name, default)
    try:
        return row[index]
    except (IndexError, KeyError, TypeError):
        return getattr(row, name, default)


def _rule_value(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "(unknown)"
    return str(value)


def rule_coverage(rows: Iterable[Any]) -> dict:
    """Build rule coverage aggregates from joined identity and registry rows."""
    grouped: dict[str, dict[str, Any]] = {}
    all_servers: set[Any] = set()

    for row in rows:
        rule = _rule_value(_value(row, "rule", 0))
        server_id = _value(row, "server_id", 1)
        identity_key = _value(row, "identity_key", 2)
        canonical_server_id = _value(row, "canonical_server_id", 3)
        identity_class = _value(row, "identity_class", 4)
        risk_tier = _value(row, "risk_tier", 5)

        bucket = grouped.setdefault(
            rule,
            {
                "servers": set(),
                "identity_keys": set(),
                "canonical_servers": set(),
                "classes": set(),
                "tier_canonical_servers": {tier: set() for tier in _TIERS},
            },
        )

        all_servers.add(server_id)
        bucket["servers"].add(server_id)
        bucket["identity_keys"].add(identity_key)
        bucket["canonical_servers"].add(canonical_server_id)
        bucket["classes"].add(identity_class)

        tier = str(risk_tier).upper() if risk_tier is not None else ""
        if tier in _TIERS:
            bucket["tier_canonical_servers"][tier].add(canonical_server_id)

    rules = []
    for rule in sorted(grouped):
        bucket = grouped[rule]
        rules.append(
            {
                "rule": rule,
                "servers": len(bucket["servers"]),
                "identity_keys": len(bucket["identity_keys"]),
                "canonical_servers": len(bucket["canonical_servers"]),
                "classes": len(bucket["classes"]),
                "tiers": {
                    tier: len(bucket["tier_canonical_servers"][tier])
                    for tier in _TIERS
                },
            }
        )

    return {
        "rules": rules,
        "total_servers": len(all_servers),
        "distinct_rules": len(grouped),
    }


def query_rule_coverage(db: Session) -> dict:
    """Read the authoritative app tables and return rule coverage aggregates."""
    rows = db.execute(
        select(
            ServerIdentity.rule,
            ServerIdentity.server_id,
            ServerIdentity.identity_key,
            ServerIdentity.canonical_server_id,
            ServerIdentity.identity_class,
            McpServerRegistry.risk_tier,
        )
        .select_from(ServerIdentity)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == ServerIdentity.server_id,
        )
    ).all()
    return rule_coverage(rows)


def load_rule_coverage(db: Session) -> dict:
    """Compatibility alias for consumers that use a load-style data helper."""
    return query_rule_coverage(db)


if __name__ == "__main__":
    test_rows = [
        ("domain", "s1", "example.com", "canon-1", "domain", "HIGH"),
        ("domain", "s2", "example.com", "canon-1", "domain", "HIGH"),
        ("domain", "s3", "other.test", "canon-2", "domain", "MEDIUM"),
        ("domain", "s4", "other.test", "canon-2", "domain", "LOW"),
        ("package", "s5", "pkg:a", "canon-3", "package", "MEDIUM"),
        ("package", "s6", "pkg:b", "canon-4", "package", "LOW"),
    ]
    result = rule_coverage(test_rows)
    assert result["distinct_rules"] == 2
    assert result["total_servers"] == 6
    assert result["rules"][0]["servers"] == 4
    assert result["rules"][1]["servers"] == 2
    print("PASS")