CANONICAL_AXES = frozenset(
    {
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    }
)
CANONICAL_TIERS = ("low", "medium", "high", "critical")
_TIER_RANK = {tier: index for index, tier in enumerate(CANONICAL_TIERS)}
_RULE_VERSION = "axis-risk-tier-v1"


def _probability(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite")
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")
    return number


def risk_tier_for_axis(p_top: float, escalated: bool = False) -> str:
    probability = _probability(p_top, "p_top")
    if not isinstance(escalated, bool):
        raise ValueError("escalated must be a bool")
    if escalated:
        return "critical"
    if probability >= 0.8:
        return "critical"
    if probability >= 0.6:
        return "high"
    if probability >= 0.4:
        return "medium"
    return "low"


def compute_tier(probabilities: dict) -> tuple[str, dict]:
    if not isinstance(probabilities, dict):
        raise ValueError("probabilities must be a dict")

    axis_name = probabilities.get("axis_name")
    if axis_name not in CANONICAL_AXES:
        raise ValueError(f"unsupported axis_name: {axis_name!r}")

    p_top = _probability(probabilities.get("p_top"), "p_top")
    p_critical = _probability(probabilities.get("p_critical"), "p_critical")
    p_danger = _probability(probabilities.get("p_danger"), "p_danger")
    escalated = probabilities.get("escalated", False)
    if not isinstance(escalated, bool):
        raise ValueError("escalated must be a bool")

    if p_critical >= 0.5:
        tier = "critical"
    elif p_danger >= 0.5:
        tier = "high"
    else:
        tier = risk_tier_for_axis(p_top, escalated)

    inputs = {
        "axis_name": axis_name,
        "p_top": p_top,
        "p_critical": p_critical,
        "p_danger": p_danger,
        "escalated": escalated,
    }
    evidence = {
        "tier": tier,
        "rule_version": _RULE_VERSION,
        "inputs": inputs,
        "contributing_axes": [axis_name],
    }
    return tier, evidence


def aggregate_source_tiers(rows: list[dict]) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise ValueError("rows must be a list")

    aggregated: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each row must be a dict")
        source = row.get("registry_source")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("registry_source must be a non-empty string")

        tier, evidence = compute_tier(row)
        source_result = aggregated.setdefault(
            source,
            {
                "tier": "low",
                "tier_counts": {name: 0 for name in CANONICAL_TIERS},
                "rule_version": _RULE_VERSION,
                "contributing_axes": [],
            },
        )
        source_result["tier_counts"][tier] += 1
        if _TIER_RANK[tier] > _TIER_RANK[source_result["tier"]]:
            source_result["tier"] = tier
        for axis in evidence["contributing_axes"]:
            if axis not in source_result["contributing_axes"]:
                source_result["contributing_axes"].append(axis)

    for source_result in aggregated.values():
        source_result["contributing_axes"].sort()
    return aggregated


if __name__ == "__main__":
    known_inputs = [
        (
            {
                "axis_name": "overall_risk",
                "p_top": 0.95,
                "p_critical": 0.92,
                "p_danger": 0.04,
                "escalated": False,
            },
            "critical",
        ),
        (
            {
                "axis_name": "network_egress",
                "p_top": 0.70,
                "p_critical": 0.05,
                "p_danger": 0.75,
                "escalated": False,
            },
            "high",
        ),
        (
            {
                "axis_name": "auth_strength",
                "p_top": 0.50,
                "p_critical": 0.04,
                "p_danger": 0.10,
                "escalated": False,
            },
            "medium",
        ),
        (
            {
                "axis_name": "maintainer_trust",
                "p_top": 0.20,
                "p_critical": 0.01,
                "p_danger": 0.02,
                "escalated": False,
            },
            "low",
        ),
    ]

    for probability_input, expected_tier in known_inputs:
        tier, evidence = compute_tier(probability_input)
        assert tier == expected_tier
        assert evidence["tier"] == expected_tier
        assert evidence["contributing_axes"] == [probability_input["axis_name"]]
        assert set(evidence) == {
            "tier",
            "rule_version",
            "inputs",
            "contributing_axes",
        }

    source_rows = []
    for probability_input, _ in known_inputs:
        source_rows.append(
            {
                **probability_input,
                "registry_source": "example-registry",
            }
        )

    source_tiers = aggregate_source_tiers(source_rows)
    assert set(source_tiers) == {"example-registry"}
    assert sum(source_tiers["example-registry"]["tier_counts"].values()) == len(
        source_rows
    )
    assert source_tiers["example-registry"]["tier"] == "critical"
    assert "overall_risk" in source_tiers["example-registry"]["contributing_axes"]

    print("PASS")