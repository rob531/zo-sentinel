#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""risk_tier_evidence_ledger_report

Standalone report generator that builds a per‑server evidence ledger
showing axis scores, derived risk tier and supporting evidence rows.
"""

from __future__ import annotations

from typing import Callable, List, Dict, Any, Optional

# ---------------------------------------------------------------------------


def _default_compute_tier(overall_p_top: Optional[float]) -> str:
    """Derive tier from overall risk ``p_top`` according to spec."""
    if overall_p_top is None:
        return "UNKNOWN"
    if overall_p_top >= 0.75:
        return "LOW"
    if overall_p_top >= 0.45:
        return "MEDIUM"
    return "HIGH"


def build_ledger(
    servers: List[Dict[str, Any]],
    axis_rows: List[Dict[str, Any]],
    tier_of: Optional[Callable[[Dict[str, Any]], str]] = None,
) -> List[Dict[str, Any]]:
    """
    Build a ledger entry for each server.

    Parameters
    ----------
    servers: list of dicts with keys ``server_id``, ``name`` and ``risk_tier``.
    axis_rows: list of dicts with keys ``server_id``, ``axis_name``, ``label``,
        ``label_index``, ``p_top``, ``escalated`` and ``scored_at``.
    tier_of: optional callable that receives a mapping of axis labels for a
        server and returns a tier string.  If omitted the default overall‑risk
        logic is used.

    Returns
    -------
    list of ledger dicts as described in the task specification.
    """
    # Index axis rows by server_id for quick lookup
    rows_by_server: Dict[int, List[Dict[str, Any]]] = {}
    for row in axis_rows:
        rows_by_server.setdefault(row["server_id"], []).append(row)

    # Determine the full set of axis names (excluding the overall risk row)
    all_axis_names = {
        r["axis_name"]
        for r in axis_rows
        if r["axis_name"] != "overall_risk"
    }

    ledger: List[Dict[str, Any]] = []

    for srv in servers:
        sid = srv["server_id"]
        name = srv.get("name", "")
        reported_tier = srv.get("risk_tier", "UNKNOWN")

        server_rows = rows_by_server.get(sid, [])

        # Separate overall risk row (if any) from the regular axes
        overall_row = next(
            (r for r in server_rows if r["axis_name"] == "overall_risk"), None
        )
        overall_p_top = overall_row["p_top"] if overall_row else None

        # Compute tier
        if tier_of is not None:
            # Build a simple label dict for the callable (axis_name -> label)
            label_dict = {
                r["axis_name"]: r["label"] for r in server_rows if r["axis_name"] != "overall_risk"
            }
            computed_tier = tier_of(label_dict)
        else:
            computed_tier = _default_compute_tier(overall_p_top)

        # Build sorted axes list (exclude overall risk)
        axes = sorted(
            (
                {
                    "axis_name": r["axis_name"],
                    "label": r["label"],
                    "p_top": r["p_top"],
                    "escalated": r["escalated"],
                    "scored_at": r["scored_at"],
                }
                for r in server_rows
                if r["axis_name"] != "overall_risk"
            ),
            key=lambda d: next(
                r["label_index"]
                for r in server_rows
                if r["axis_name"] == d["axis_name"]
            ),
        )

        present_axis_names = {a["axis_name"] for a in axes}
        missing_axes = sorted(list(all_axis_names - present_axis_names))

        ledger.append(
            {
                "server_id": sid,
                "name": name,
                "reported_tier": reported_tier,
                "computed_tier": computed_tier,
                "tier_mismatch": reported_tier != computed_tier,
                "axes": axes,
                "missing_axes": missing_axes,
                "evidence_rows": len(server_rows),
            }
        )

    return ledger


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Fixture data for self‑test
    servers_fixture = [
        {"server_id": 1, "name": "srv_low", "risk_tier": "LOW"},
        {"server_id": 2, "name": "srv_high", "risk_tier": "HIGH"},
        {"server_id": 3, "name": "srv_unknown", "risk_tier": "MEDIUM"},
    ]

    axis_names = ["axis1", "axis2", "axis3", "axis4", "axis5", "axis6", "axis7"]

    axis_rows_fixture: List[Dict[str, Any]] = []

    # Server 1 – complete set, overall risk LOW (p_top 0.80)
    for idx, an in enumerate(axis_names):
        axis_rows_fixture.append(
            {
                "server_id": 1,
                "axis_name": an,
                "label": f"{an}_label",
                "label_index": idx,
                "p_top": 0.90 - idx * 0.01,
                "escalated": False,
                "scored_at": "2023-01-01T00:00:00Z",
            }
        )
    axis_rows_fixture.append(
        {
            "server_id": 1,
            "axis_name": "overall_risk",
            "label": "overall_low",
            "label_index": 99,
            "p_top": 0.80,
            "escalated": False,
            "scored_at": "2023-01-01T00:00:00Z",
        }
    )

    # Server 2 – complete set, overall risk HIGH (p_top 0.30)
    for idx, an in enumerate(axis_names):
        axis_rows_fixture.append(
            {
                "server_id": 2,
                "axis_name": an,
                "label": f"{an}_label",
                "label_index": idx,
                "p_top": 0.60 - idx * 0.02,
                "escalated": True,
                "scored_at": "2023-01-02T00:00:00Z",
            }
        )
    axis_rows_fixture.append(
        {
            "server_id": 2,
            "axis_name": "overall_risk",
            "label": "overall_high",
            "label_index": 99,
            "p_top": 0.30,
            "escalated": True,
            "scored_at": "2023-01-02T00:00:00Z",
        }
    )

    # Server 3 – only three axes, no overall risk row
    for idx, an in enumerate(axis_names[:3]):
        axis_rows_fixture.append(
            {
                "server_id": 3,
                "axis_name": an,
                "label": f"{an}_label",
                "label_index": idx,
                "p_top": 0.70 - idx * 0.05,
                "escalated": False,
                "scored_at": "2023-01-03T00:00:00Z",
            }
        )

    ledger = build_ledger(servers_fixture, axis_rows_fixture)

    # ---- Assertions -------------------------------------------------------
    assert len(ledger) == 3, "ledger length mismatch"

    first = ledger[0]
    assert not first["tier_mismatch"], "first server tier mismatch"
    assert len(first["axes"]) == 7, "first server should have 7 axes"

    third = ledger[2]
    assert len(third["missing_axes"]) == 4, "third server missing axes count"
    assert third["computed_tier"] == "UNKNOWN", "third server computed tier"

    # Verify axes are sorted by label_index
    for entry in ledger:
        indices = [
            next(
                r["label_index"]
                for r in axis_rows_fixture
                if r["server_id"] == entry["server_id"]
                and r["axis_name"] == a["axis_name"]
            )
            for a in entry["axes"]
        ]
        assert indices == sorted(indices), f"axes not sorted for server {entry['server_id']}"

    print("PASS")