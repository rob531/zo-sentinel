"""Logic layer for axis model-version churn analysis."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _value(value: Any) -> str:
    if value is None or value == "":
        return "unknown"
    return str(value)


def _timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def build_model_version_churn(rows: list[dict]) -> dict:
    """Build churn statistics from mcp_llm_axis_scores records."""
    models: Dict[tuple[str, str], Dict[str, Any]] = {}
    adapter_sets: Dict[str, set[str]] = {}
    total_rows = 0

    for row in rows:
        total_rows += 1
        model_version = _value(row.get("model_version"))
        adapter_sha256 = _value(row.get("adapter_sha256"))
        key = (model_version, adapter_sha256)

        if key not in models:
            models[key] = {
                "model_version": model_version,
                "adapter_sha256": adapter_sha256,
                "rows": 0,
                "distinct_servers": 0,
                "axes_covered": [],
                "first_scored_at": None,
                "last_scored_at": None,
            }
            adapter_sets.setdefault(model_version, set())

        model = models[key]
        model["rows"] += 1
        adapter_sets[model_version].add(adapter_sha256)

        server_id = row.get("server_id")
        if server_id is not None:
            model.setdefault("_servers", set()).add(server_id)

        axis_name = row.get("axis_name")
        if axis_name is not None and str(axis_name) not in model["axes_covered"]:
            model["axes_covered"].append(str(axis_name))

        scored_at = _timestamp(row.get("scored_at"))
        if scored_at is not None:
            if model["first_scored_at"] is None or scored_at < model["first_scored_at"]:
                model["first_scored_at"] = scored_at
            if model["last_scored_at"] is None or scored_at > model["last_scored_at"]:
                model["last_scored_at"] = scored_at

    output_models = []
    for model in models.values():
        servers = model.pop("_servers", set())
        model["distinct_servers"] = len(servers)
        model["axes_covered"] = sorted(model["axes_covered"])
        output_models.append(model)

    output_models.sort(
        key=lambda item: (
            -item["rows"],
            item["model_version"],
            item["adapter_sha256"],
        )
    )

    adapter_counts = [
        {"model_version": model_version, "adapters": len(adapters)}
        for model_version, adapters in sorted(adapter_sets.items())
    ]

    return {
        "total_rows": total_rows,
        "models": output_models,
        "adapter_counts": adapter_counts,
    }


def fetch_model_version_churn_rows(db: Session) -> list[dict]:
    """Read the six required axis-score columns from the real ORM model."""
    statement = select(
        func.coalesce(McpLlmAxisScore.model_version, "unknown").label("model_version"),
        func.coalesce(McpLlmAxisScore.adapter_sha256, "unknown").label("adapter_sha256"),
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.scored_at,
    )
    return [dict(row) for row in db.execute(statement).mappings().all()]


def load_model_version_churn(db: Session) -> dict:
    """Read real axis scores and compute the churn result."""
    return build_model_version_churn(fetch_model_version_churn_rows(db))


def get_model_version_churn(db: Session = Depends(get_session)) -> dict:
    """FastAPI dependency exposing the real-data churn result."""
    return load_model_version_churn(db)


def apply_model_limit(result: dict, limit: int | None = None) -> dict:
    """Cap model entries while preserving all aggregate totals."""
    if limit is None:
        return result
    limited = dict(result)
    limited["models"] = result["models"][: max(0, int(limit))]
    return limited


if __name__ == "__main__":
    test_rows = [
        {
            "server_id": "server-1",
            "axis_name": "quality",
            "model_version": "model-a",
            "adapter_sha256": "adapter-1",
            "scored_at": "2025-01-01T00:00:00",
        },
        {
            "server_id": "server-2",
            "axis_name": "safety",
            "model_version": "model-a",
            "adapter_sha256": "adapter-2",
            "scored_at": "2025-01-02T00:00:00",
        },
        {
            "server_id": "server-3",
            "axis_name": "quality",
            "model_version": "model-b",
            "adapter_sha256": "adapter-3",
            "scored_at": "2025-01-03T00:00:00",
        },
        {
            "server_id": "server-4",
            "axis_name": "safety",
            "model_version": None,
            "adapter_sha256": None,
            "scored_at": "2025-01-04T00:00:00",
        },
    ]
    test_result = build_model_version_churn(test_rows)
    assert len(test_result["models"]) == 4
    assert next(
        item for item in test_result["adapter_counts"]
        if item["model_version"] == "model-a"
    )["adapters"] == 2
    assert test_result["total_rows"] == len(test_rows)
    print("PASS")