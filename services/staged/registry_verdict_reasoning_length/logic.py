from __future__ import annotations

from statistics import median
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKETS = ("0", "1-99", "100-299", "300-599", "600-1199", "1200+")
router = APIRouter(prefix="/api")


def registry_verdict_reasoning_length(db: Session) -> Dict[str, Any]:
    """Compute reasoning-length buckets and per-verdict statistics."""
    rows = db.execute(
        select(McpServerRegistry.verdict, McpServerRegistry.verdict_reasoning)
    ).all()

    bucket_counts = {bucket: 0 for bucket in BUCKETS}
    verdict_lengths: Dict[str, List[int]] = {}
    verdict_empty_counts: Dict[str, int] = {}

    for verdict, reasoning in rows:
        length = len(reasoning) if reasoning is not None else 0
        verdict_key = verdict if verdict is not None else "unknown"

        if length == 0:
            bucket_counts["0"] += 1
        elif length < 100:
            bucket_counts["1-99"] += 1
        elif length < 300:
            bucket_counts["100-299"] += 1
        elif length < 600:
            bucket_counts["300-599"] += 1
        elif length < 1200:
            bucket_counts["600-1199"] += 1
        else:
            bucket_counts["1200+"] += 1

        verdict_lengths.setdefault(verdict_key, []).append(length)
        if not reasoning:
            verdict_empty_counts[verdict_key] = verdict_empty_counts.get(verdict_key, 0) + 1

    by_verdict: List[Dict[str, Any]] = []
    for verdict in sorted(verdict_lengths):
        lengths = verdict_lengths[verdict]
        by_verdict.append(
            {
                "verdict": verdict,
                "count": len(lengths),
                "empty_count": verdict_empty_counts.get(verdict, 0),
                "avg_len": sum(lengths) / len(lengths),
                "median_len": median(lengths),
            }
        )

    return {
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in BUCKETS
        ],
        "by_verdict": by_verdict,
        "total_rows": len(rows),
    }


@router.get("/registry/reasoning-length")
def registry_verdict_reasoning_length_endpoint(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return registry_verdict_reasoning_length(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    db = session_factory()
    values = [
        ("server-null", "safe", None),
        ("server-empty", "safe", ""),
        ("server-50", "safe", "x" * 50),
        ("server-200", "risky", "y" * 200),
        ("server-700", "risky", "z" * 700),
    ]
    for server_id, verdict, reasoning in values:
        db.add(
            McpServerRegistry(
                server_id=server_id,
                name=server_id,
                verdict=verdict,
                verdict_reasoning=reasoning,
            )
        )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/registry/reasoning-length")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rows"] == 5
    assert sum(item["count"] for item in payload["buckets"]) == 5
    assert next(
        item["count"]
        for item in payload["buckets"]
        if item["bucket"] == "600-1199"
    ) == 1
    assert {item["verdict"] for item in payload["by_verdict"]} == {"safe", "risky"}
    print("PASS")