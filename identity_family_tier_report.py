from collections import defaultdict
from typing import Any

from fastapi import Depends
from app.db import get_session
from app.models import McpServerRegistry, ServerIdentity


_DB_DEPENDENCY = Depends(get_session)


def compute_family_tier_report(rows: list[dict]) -> dict:
    """Compute tier agreement for canonical identity families."""
    family_members: dict[str, list[dict]] = defaultdict(list)
    tier_counts: dict[str, int] = defaultdict(int)

    for row in rows:
        canonical_server_id = str(row["canonical_server_id"])
        family_members[canonical_server_id].append(row)

        risk_tier = row.get("risk_tier")
        tier = "UNSCORED" if risk_tier is None else str(risk_tier)
        tier_counts[tier] += 1

    families = []
    disagreeing_families = []

    for canonical_server_id in sorted(family_members):
        members = family_members[canonical_server_id]
        tiers: dict[str, int] = defaultdict(int)

        for row in members:
            risk_tier = row.get("risk_tier")
            tier = "UNSCORED" if risk_tier is None else str(risk_tier)
            tiers[tier] += 1

        sorted_tiers = {
            tier: tiers[tier]
            for tier in sorted(tiers)
        }
        agrees = len(sorted_tiers) <= 1
        tier = next(iter(sorted_tiers)) if agrees else None

        trust_scores = [
            float(row["trust_score"])
            for row in members
            if row.get("trust_score") is not None
        ]
        mean_trust_score = (
            sum(trust_scores) / len(trust_scores)
            if trust_scores
            else None
        )

        family = {
            "canonical_server_id": canonical_server_id,
            "member_count": len(members),
            "tiers": sorted_tiers,
            "agrees": agrees,
            "tier": tier,
            "mean_trust_score": mean_trust_score,
        }
        families.append(family)

        if not agrees:
            disagreeing_families.append(family)

    return {
        "total_servers": len(rows),
        "families": families,
        "disagreeing_families": disagreeing_families,
        "tier_counts": {
            tier: tier_counts[tier]
            for tier in sorted(tier_counts)
        },
    }


def _fit(value: Any, width: int) -> str:
    text = str(value)
    if len(text) <= width:
        return text.ljust(width)
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def render_report(report: dict) -> str:
    """Render a fixed-width text table for a family tier report."""
    widths = (30, 8, 44, 8, 28, 16)
    header = (
        _fit("canonical_server_id", widths[0])
        + " "
        + _fit("members", widths[1])
        + " "
        + _fit("tiers", widths[2])
        + " "
        + _fit("agrees", widths[3])
        + " "
        + _fit("tier", widths[4])
        + " "
        + _fit("mean_trust", widths[5])
    )
    separator = "-" * len(header)

    lines = [
        f"TOTAL SERVERS: {report.get('total_servers', 0)}",
        header,
        separator,
    ]

    for family in report.get("families", []):
        tiers = ", ".join(
            f"{tier}={count}"
            for tier, count in family.get("tiers", {}).items()
        )
        mean_trust = family.get("mean_trust_score")
        mean_trust_text = "n/a" if mean_trust is None else f"{mean_trust:.6f}"
        lines.append(
            _fit(family.get("canonical_server_id", ""), widths[0])
            + " "
            + _fit(family.get("member_count", 0), widths[1])
            + " "
            + _fit(tiers, widths[2])
            + " "
            + _fit("yes" if family.get("agrees") else "no", widths[3])
            + " "
            + _fit(family.get("tier") or "n/a", widths[4])
            + " "
            + _fit(mean_trust_text, widths[5])
        )

    lines.append(separator)
    lines.append("TIER COUNTS")
    tier_counts = report.get("tier_counts", {})
    if tier_counts:
        for tier, count in tier_counts.items():
            lines.append(f"  {tier}: {count}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


if __name__ == "__main__":
    synthetic_rows = [
        {
            "server_id": "server-a-1",
            "canonical_server_id": "family-a",
            "identity_class": "duplicate",
            "risk_tier": "CAUTION_LIMITED",
            "trust_score": 0.8,
        },
        {
            "server_id": "server-a-2",
            "canonical_server_id": "family-a",
            "identity_class": "duplicate",
            "risk_tier": "CAUTION_LIMITED",
            "trust_score": 0.9,
        },
        {
            "server_id": "server-a-3",
            "canonical_server_id": "family-a",
            "identity_class": "duplicate",
            "risk_tier": "CAUTION_LIMITED",
            "trust_score": 0.7,
        },
        {
            "server_id": "server-b-1",
            "canonical_server_id": "family-b",
            "identity_class": "duplicate",
            "risk_tier": "TRUSTED_GENERAL",
            "trust_score": 0.95,
        },
        {
            "server_id": "server-b-2",
            "canonical_server_id": "family-b",
            "identity_class": "duplicate",
            "risk_tier": "HIGH_RISK_ISOLATED",
            "trust_score": 0.2,
        },
        {
            "server_id": "server-c-1",
            "canonical_server_id": "family-c",
            "identity_class": "unique",
            "risk_tier": None,
            "trust_score": None,
        },
    ]

    report = compute_family_tier_report(synthetic_rows)

    assert report["total_servers"] == 6
    assert any(
        family["canonical_server_id"] == "family-b"
        for family in report["disagreeing_families"]
    )
    family_a = next(
        family
        for family in report["families"]
        if family["canonical_server_id"] == "family-a"
    )
    assert family_a["agrees"] is True
    assert family_a["tier"] == "CAUTION_LIMITED"

    rendered = render_report(report)
    assert rendered
    assert "CAUTION_LIMITED" in rendered

    print("PASS")