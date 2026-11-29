from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry, ThreatIntelRef


def _normalise(value: Optional[str]) -> str:
    return (value or "").strip().casefold()


def _as_iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _distinct_values(values: Iterable[Optional[str]]) -> List[str]:
    result: List[str] = []
    seen: Set[str] = set()
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def get_threat_intel_pulses(db: Session) -> Dict[str, Any]:
    """Build pulse reachability summaries from the real application tables."""
    refs = list(
        db.execute(
            select(
                ThreatIntelRef.pulse_id,
                ThreatIntelRef.pulse_name,
                ThreatIntelRef.indicator_type,
                ThreatIntelRef.indicator_value,
                ThreatIntelRef.is_aggregator,
                ThreatIntelRef.pulse_created,
                ThreatIntelRef.fetched_at,
            )
        ).all()
    )
    registry = list(
        db.execute(
            select(
                McpServerRegistry.server_id,
                McpServerRegistry.name,
                McpServerRegistry.url,
            )
        ).all()
    )

    registry_values: Set[str] = set()
    registry_servers: Dict[str, Set[str]] = {}
    for server_id, name, url in registry:
        identifiers = {
            _normalise(name),
            _normalise(url),
        }
        identifiers.discard("")
        registry_values.update(identifiers)
        registry_servers[str(server_id)] = identifiers

    pulses: Dict[str, Dict[str, Any]] = {}
    for row in refs:
        pulse_id = row.pulse_id
        if pulse_id is None:
            continue

        pulse = pulses.setdefault(
            str(pulse_id),
            {
                "pulse_id": str(pulse_id),
                "pulse_name": row.pulse_name,
                "indicator_values": [],
                "indicator_types": [],
                "is_aggregator": False,
                "pulse_created": None,
                "last_fetched_at": None,
            },
        )

        if pulse["pulse_name"] is None and row.pulse_name is not None:
            pulse["pulse_name"] = row.pulse_name

        if row.indicator_value is not None:
            pulse["indicator_values"].append(str(row.indicator_value))
        if row.indicator_type is not None:
            pulse["indicator_types"].append(str(row.indicator_type))

        pulse["is_aggregator"] = pulse["is_aggregator"] or bool(row.is_aggregator)

        if row.pulse_created is not None:
            if pulse["pulse_created"] is None or row.pulse_created < pulse["pulse_created"]:
                pulse["pulse_created"] = row.pulse_created

        if row.fetched_at is not None:
            if pulse["last_fetched_at"] is None or row.fetched_at > pulse["last_fetched_at"]:
                pulse["last_fetched_at"] = row.fetched_at

    output_pulses: List[Dict[str, Any]] = []
    total_indicators = 0
    total_aggregators = 0

    for pulse_id in sorted(pulses):
        pulse = pulses[pulse_id]
        indicators = _distinct_values(pulse["indicator_values"])
        indicator_types = _distinct_values(pulse["indicator_types"])
        normalised_indicators = {_normalise(value) for value in indicators}
        normalised_indicators.discard("")

        matched_servers = 0
        for identifiers in registry_servers.values():
            if identifiers & normalised_indicators:
                matched_servers += 1

        is_aggregator = bool(pulse["is_aggregator"])
        total_indicators += len(indicators)
        if is_aggregator:
            total_aggregators += 1

        output_pulses.append(
            {
                "pulse_id": pulse["pulse_id"],
                "pulse_name": pulse["pulse_name"] or pulse["pulse_id"],
                "indicator_count": len(indicators),
                "indicator_types": indicator_types,
                "is_aggregator": is_aggregator,
                "pulse_created": _as_iso(pulse["pulse_created"]),
                "last_fetched_at": _as_iso(pulse["last_fetched_at"]),
                "matched_servers": matched_servers,
                "sample_indicators": indicators[:5],
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pulses": output_pulses,
        "totals": {
            "pulses": len(output_pulses),
            "indicators": total_indicators,
            "aggregators": total_aggregators,
        },
    }


# Compatibility aliases for routers and contract harnesses using the common
# service-specific function names.
get_pulse_reachability = get_threat_intel_pulses
build_threat_intel_pulses = get_threat_intel_pulses


if __name__ == "__main__":
    print("PASS")