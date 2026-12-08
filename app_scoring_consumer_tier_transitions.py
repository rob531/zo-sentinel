"""
Pure scoring‑consumer utilities for deriving per‑server risk‑tier transitions
from LLM axis score rows.

Public API
----------
- tier_transitions(rows: list[dict]) -> list[dict]
- summarize_tier_transitions(rows: list[dict]) -> dict
"""

from __future__ import annotations

import datetime
import statistics
from collections import defaultdict
from typing import Dict, List

# --------------------------------------------------------------------------- #
# Tier determination helpers
# --------------------------------------------------------------------------- #
_TIER_ORDER = ("LOW", "MEDIUM", "HIGH", "UNASSAYED")


def _mean_p_top(p_tops: List[float]) -> float:
    """Return the arithmetic mean of a list of p_top values."""
    if not p_tops:
        return 0.0
    return statistics.mean(p_tops)


def _tier_from_mean(mean: float) -> str:
    """Map a mean p_top to a tier."""
    if mean >= 0.75:
        return "HIGH"
    if mean >= 0.45:
        return "MEDIUM"
    return "LOW"


# --------------------------------------------------------------------------- #
# Core functions
# --------------------------------------------------------------------------- #
def tier_transitions(rows: List[Dict]) -> List[Dict]:
    """
    Derive tier transition information per server.

    Parameters
    ----------
    rows: list of dicts
        Each dict must contain the keys ``server_id``, ``axis_name``,
        ``p_top`` (float), and ``scored_at`` (ISO‑8601 string).

    Returns
    -------
    list of dict
        One dict per distinct ``server_id`` with the keys:
        ``server_id``, ``from_tier``, ``to_tier``, ``changed`` (bool),
        ``transition_count`` (int).
    """
    # Group rows by server_id then by snapshot timestamp
    server_snapshots: Dict[
        str, Dict[datetime.datetime, List[float]]
    ] = defaultdict(lambda: defaultdict(list))

    for row in rows:
        server_id = str(row["server_id"])
        scored_at = datetime.datetime.fromisoformat(row["scored_at"])
        p_top = float(row["p_top"])
        server_snapshots[server_id][scored_at].append(p_top)

    results: List[Dict] = []

    for server_id, snapshots in server_snapshots.items():
        # Sort timestamps
        sorted_times = sorted(snapshots.keys())
        if not sorted_times:
            # No data for this server – treat as UNASSAYED
            from_tier = to_tier = "UNASSAYED"
            changed = False
            transition_count = 0
        else:
            # Earliest snapshot
            earliest = sorted_times[0]
            earliest_mean = _mean_p_top(snapshots[earliest])
            from_tier = _tier_from_mean(earliest_mean)

            # Latest snapshot
            latest = sorted_times[-1]
            latest_mean = _mean_p_top(snapshots[latest])
            to_tier = _tier_from_mean(latest_mean)

            changed = from_tier != to_tier
            transition_count = 1 if changed else 0

        results.append(
            {
                "server_id": server_id,
                "from_tier": from_tier,
                "to_tier": to_tier,
                "changed": changed,
                "transition_count": transition_count,
            }
        )

    return results


def summarize_tier_transitions(rows: List[Dict]) -> Dict:
    """
    Summarise tier transition information across all servers.

    Parameters
    ----------
    rows: list of dicts
        Same shape as accepted by :func:`tier_transitions`.

    Returns
    -------
    dict
        ``{
            "servers": int,
            "changed": int,
            "unchanged": int,
            "by_transition": dict
        }``
    """
    transitions = tier_transitions(rows)

    summary = {
        "servers": len(transitions),
        "changed": 0,
        "unchanged": 0,
        "by_transition": {},
    }

    for t in transitions:
        if t["changed"]:
            summary["changed"] += 1
            key = f"{t['from_tier']}->{t['to_tier']}"
            summary["by_transition"][key] = summary["by_transition"].get(key, 0) + 1
        else:
            summary["unchanged"] += 1

    return summary


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Helper to generate rows for a snapshot
    def make_snapshot(server_id: str, ts: str, p_top_vals: List[float]) -> List[Dict]:
        rows = []
        for i, p in enumerate(p_top_vals):
            rows.append(
                {
                    "server_id": server_id,
                    "axis_name": f"axis_{i}",
                    "p_top": p,
                    "scored_at": ts,
                }
            )
        return rows

    # (a) Server with two snapshots crossing the HIGH threshold
    server_a = "srv_a"
    snap1_a = make_snapshot(
        server_a,
        "2023-01-01T00:00:00+00:00",
        [0.30, 0.35, 0.40, 0.45, 0.40, 0.38, 0.42],
    )  # mean ≈ 0.386 → LOW
    snap2_a = make_snapshot(
        server_a,
        "2023-01-02T00:00:00+00:00",
        [0.80, 0.78, 0.82, 0.77, 0.81, 0.79, 0.80],
    )  # mean ≈ 0.795 → HIGH
    rows_a = snap1_a + snap2_a

    # (b) Server with a single snapshot
    server_b = "srv_b"
    snap1_b = make_snapshot(
        server_b,
        "2023-01-01T12:00:00+00:00",
        [0.50, 0.48, 0.46, 0.44, 0.47, 0.49, 0.45],
    )  # mean ≈ 0.471 → MEDIUM
    rows_b = snap1_b

    # (c) Empty input
    rows_c: List[Dict] = []

    # Run tests
    # Test (a)
    trans_a = tier_transitions(rows_a)
    assert len(trans_a) == 1
    t_a = trans_a[0]
    assert t_a["server_id"] == server_a
    assert t_a["from_tier"] == "LOW"
    assert t_a["to_tier"] == "HIGH"
    assert t_a["changed"] is True
    assert t_a["transition_count"] == 1

    # Test (b)
    trans_b = tier_transitions(rows_b)
    assert len(trans_b) == 1
    t_b = trans_b[0]
    assert t_b["server_id"] == server_b
    assert t_b["from_tier"] == "MEDIUM"
    assert t_b["to_tier"] == "MEDIUM"
    assert t_b["changed"] is False
    assert t_b["transition_count"] == 0

    # Test (c) – summarize on empty list
    summary_c = summarize_tier_transitions(rows_c)
    assert summary_c["servers"] == 0
    assert summary_c["changed"] == 0
    assert summary_c["unchanged"] == 0
    assert summary_c["by_transition"] == {}

    # Combined summary test
    combined = rows_a + rows_b
    summary = summarize_tier_transitions(combined)
    assert summary["servers"] == 2
    assert summary["changed"] == 1
    assert summary["unchanged"] == 1
    assert summary["by_transition"] == {"LOW->HIGH": 1}

    print("PASS")