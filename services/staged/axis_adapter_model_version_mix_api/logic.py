"""Logic for the axis model/adapter mix service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


VariantRow = Tuple[str, Optional[str], int, Optional[datetime]]


def _aggregate_variants(rows: Iterable[VariantRow]) -> Dict[str, Any]:
    axes: Dict[str, Dict[str, Any]] = {}

    for axis_name, model_version, adapter_sha256, last_scored_at in rows:
        axis = axes.setdefault(
            axis_name,
            {
                "axis_name": axis_name,
                "total_rows": 0,
                "distinct_adapters": 0,
                "dominant_adapter": None,
                "variants": [],
            },
        )
        axis["total_rows"] += 1
        axis["variants"].append(
            {
                "model_version": model_version,
                "adapter_sha256": adapter_sha256,
                "rows": 1,
                "last_scored_at": last_scored_at,
            }
        )

    for axis in axes.values():
        adapter_rows: Dict[Optional[str], int] = {}
        adapter_variants: Dict[Optional[str], List[Dict[str, Any]]] = {}

        for variant in axis["variants"]:
            adapter = variant["adapter_sha256"]
            adapter_rows[adapter] = adapter_rows.get(adapter, 0) + variant["rows"]
            adapter_variants.setdefault(adapter, []).append(variant)

        axis["distinct_adapters"] = len(
            [adapter for adapter in adapter_rows if adapter is not None]
        )

        if adapter_rows:
            dominant_sha = max(
                adapter_rows,
                key=lambda adapter: (
                    adapter_rows[adapter],
                    adapter is not None,
                    str(adapter),
                ),
            )
            variants = adapter_variants[dominant_sha]
            dominant_variant = max(
                variants,
                key=lambda variant: (
                    variant["rows"],
                    variant["last_scored_at"] is not None,
                    variant["last_scored_at"] or datetime.min,
                    str(variant["model_version"]),
                ),
            )
            axis["dominant_adapter"] = {
                "model_version": dominant_variant["model_version"],
                "adapter_sha256": dominant_sha,
                "rows": adapter_rows[dominant_sha],
                "share": (
                    adapter_rows[dominant_sha] / axis["total_rows"]
                    if axis["total_rows"]
                    else 0.0
                ),
            }

    return {
        "axes": sorted(
            axes.values(),
            key=lambda axis: (-axis["total_rows"], axis["axis_name"]),
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_axis_model_adapter_mix(
    db: Session,
    axis_name: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return score-row mix by axis, model version, and adapter SHA-256."""
    statement = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.adapter_sha256,
        func.count().label("rows"),
        func.max(McpLlmAxisScore.scored_at).label("last_scored_at"),
    ).group_by(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.adapter_sha256,
    )

    if axis_name:
        statement = statement.where(McpLlmAxisScore.axis_name == axis_name)

    rows = db.execute(statement).all()
    variants = [
        (
            row.axis_name,
            row.model_version,
            row.adapter_sha256,
            row.last_scored_at,
        )
        for row in rows
        for _ in range(int(row.rows))
    ]

    result = _aggregate_variants(variants)
    if limit is not None:
        result["axes"] = result["axes"][: max(0, int(limit))]
    return result


def axis_model_adapter_mix(
    db: Session,
    axis_name: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility alias for the service's mix query."""
    return get_axis_model_adapter_mix(db, axis_name=axis_name, limit=limit)


def build_axis_model_adapter_mix(
    db: Session,
    axis_name: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility alias for the service's mix query."""
    return get_axis_model_adapter_mix(db, axis_name=axis_name, limit=limit)


if __name__ == "__main__":
    _rows = [
        ("risk", "model-a", "sha-a", datetime.now(timezone.utc)),
        ("risk", "model-b", "sha-b", datetime.now(timezone.utc)),
        ("safety", "model-a", "sha-a", datetime.now(timezone.utc)),
    ]
    _result = _aggregate_variants(_rows)
    assert len(_result["axes"]) == 2
    assert next(axis for axis in _result["axes"] if axis["axis_name"] == "risk")[
        "distinct_adapters"
    ] == 2
    assert next(axis for axis in _result["axes"] if axis["axis_name"] == "safety")[
        "dominant_adapter"
    ]["share"] == 1.0
    print("PASS")