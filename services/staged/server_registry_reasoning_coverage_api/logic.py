"""Data and computation layer for reasoning-coverage reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _has_reasoning(value: Optional[str]) -> bool:
    return bool(value and value.strip())


def get_reasoning_coverage(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute verdict-reasoning coverage from the real server registry."""
    statement = select(
        McpServerRegistry.registry_source,
        McpServerRegistry.verdict,
        McpServerRegistry.verdict_reasoning,
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )

    rows = db.execute(statement).all()
    total_servers = len(rows)
    with_reasoning = sum(
        1 for row in rows if _has_reasoning(row.verdict_reasoning)
    )
    missing_reasoning = total_servers - with_reasoning

    source_counts: Dict[str, Dict[str, int]] = {}
    verdict_counts: Dict[str, Dict[str, int]] = {}

    for row in rows:
        source = row.registry_source or "unknown"
        verdict = row.verdict or "unknown"
        has_reasoning = _has_reasoning(row.verdict_reasoning)

        source_bucket = source_counts.setdefault(
            source, {"total": 0, "with_reasoning": 0}
        )
        source_bucket["total"] += 1
        source_bucket["with_reasoning"] += int(has_reasoning)

        verdict_bucket = verdict_counts.setdefault(
            verdict, {"total": 0, "with_reasoning": 0}
        )
        verdict_bucket["total"] += 1
        verdict_bucket["with_reasoning"] += int(has_reasoning)

    by_source = []
    for source in sorted(source_counts):
        counts = source_counts[source]
        by_source.append(
            {
                "registry_source": source,
                "total": counts["total"],
                "with_reasoning": counts["with_reasoning"],
                "coverage_ratio": (
                    counts["with_reasoning"] / counts["total"]
                    if counts["total"]
                    else 0.0
                ),
            }
        )

    by_verdict = [
        {
            "verdict": verdict,
            "total": verdict_counts[verdict]["total"],
            "with_reasoning": verdict_counts[verdict]["with_reasoning"],
        }
        for verdict in sorted(verdict_counts)
    ]

    return {
        "total_servers": total_servers,
        "with_reasoning": with_reasoning,
        "missing_reasoning": missing_reasoning,
        "coverage_ratio": (
            with_reasoning / total_servers if total_servers else 0.0
        ),
        "by_source": by_source,
        "by_verdict": by_verdict,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def compute_reasoning_coverage(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility entry point for the reasoning-coverage computation."""
    return get_reasoning_coverage(db, registry_source)


def reasoning_coverage(
    db: Session,
    registry_source: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility entry point for the reasoning-coverage computation."""
    return get_reasoning_coverage(db, registry_source)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as seed_session:
        seed_session.add_all(
            [
                McpServerRegistry(
                    server_id="reasoning-1",
                    name="Reasoning One",
                    registry_source="registry-a",
                    verdict="trusted",
                    verdict_reasoning="Identity and behavior checks passed.",
                ),
                McpServerRegistry(
                    server_id="missing-1",
                    name="Missing One",
                    registry_source="registry-a",
                    verdict="unknown",
                    verdict_reasoning=None,
                ),
                McpServerRegistry(
                    server_id="reasoning-2",
                    name="Reasoning Two",
                    registry_source="registry-b",
                    verdict="trusted",
                    verdict_reasoning="Published provenance was verified.",
                ),
                McpServerRegistry(
                    server_id="missing-2",
                    name="Missing Two",
                    registry_source="registry-b",
                    verdict="risky",
                    verdict_reasoning="   ",
                ),
            ]
        )
        seed_session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/servers/reasoning-coverage")
    def reasoning_coverage_endpoint(db: Session = Depends(get_session)):
        return get_reasoning_coverage(db)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/servers/reasoning-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["with_reasoning"] == 2
    assert payload["missing_reasoning"] == 2
    assert payload["coverage_ratio"] == 0.5
    assert len(payload["by_source"]) == 2
    assert len(payload["by_verdict"]) == 3
    print("PASS")