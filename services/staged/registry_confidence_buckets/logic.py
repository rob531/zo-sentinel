"""logic.py -- confidence-bucket computation over the real MCP registry."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKET_DEFINITIONS: Tuple[Tuple[str, Optional[float], Optional[float]], ...] = (
    ("0.0-0.2", 0.0, 0.2),
    ("0.2-0.4", 0.2, 0.4),
    ("0.4-0.6", 0.4, 0.6),
    ("0.6-0.8", 0.6, 0.8),
    ("0.8-1.0", 0.8, 1.0),
    ("unscored", None, None),
)


def _confidence_bucket(confidence: Any) -> str:
    """Return the configured bucket name for a confidence value."""
    if confidence is None:
        return "unscored"

    value = float(confidence)
    if value < 0.2:
        return "0.0-0.2"
    if value < 0.4:
        return "0.2-0.4"
    if value < 0.6:
        return "0.4-0.6"
    if value < 0.8:
        return "0.6-0.8"
    return "0.8-1.0"


def get_confidence_buckets(
    db: Session,
    limit: int = 50,
    include_servers: bool = True,
) -> Dict[str, Any]:
    """Compute confidence buckets and their server details.

    ``limit`` limits the number of server records returned in each bucket;
    bucket counts always cover the complete registry.  The server list can be
    omitted without changing the counts.
    """
    limit = max(1, min(200, int(limit)))
    include_servers = bool(include_servers)

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.confidence,
            McpServerRegistry.risk_tier,
        ).order_by(McpServerRegistry.server_id)
    ).all()

    grouped: Dict[str, List[Dict[str, Any]]] = {
        bucket: [] for bucket, _, _ in BUCKET_DEFINITIONS
    }

    for server_id, name, confidence, risk_tier in rows:
        bucket = _confidence_bucket(confidence)
        grouped[bucket].append(
            {
                "server_id": server_id,
                "name": name,
                "confidence": (
                    None if confidence is None else float(confidence)
                ),
                "risk_tier": risk_tier,
            }
        )

    buckets: List[Dict[str, Any]] = []
    for bucket, low, high in BUCKET_DEFINITIONS:
        servers = grouped[bucket]
        bucket_result: Dict[str, Any] = {
            "bucket": bucket,
            "low": low,
            "high": high,
            "count": len(servers),
        }
        if include_servers:
            bucket_result["servers"] = servers[:limit]
        buckets.append(bucket_result)

    return {
        "buckets": buckets,
        "total": len(rows),
    }


# Keep a descriptive alias for callers that use the computation-oriented name.
build_confidence_buckets = get_confidence_buckets


def _self_test() -> None:
    """Exercise the computation against a local dependency-overridden app."""
    from fastapi import Depends, FastAPI

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/confidence-buckets")
    def confidence_buckets(
        limit: int = 50,
        include_servers: bool = True,
        db: Session = Depends(get_session),
    ):
        return get_confidence_buckets(
            db,
            limit=limit,
            include_servers=include_servers,
        )

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="confidence-1",
                    name="Confidence 1",
                    confidence=0.1,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="confidence-2",
                    name="Confidence 2",
                    confidence=0.35,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="confidence-3",
                    name="Confidence 3",
                    confidence=0.5,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="confidence-4",
                    name="Confidence 4",
                    confidence=0.75,
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="confidence-5",
                    name="Confidence 5",
                    confidence=0.95,
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="confidence-6",
                    name="Confidence 6",
                    confidence=None,
                    risk_tier="unknown",
                ),
            ]
        )
        session.commit()

        result = get_confidence_buckets(session)
        buckets = result["buckets"]

        assert len(buckets) == 6
        assert result["total"] == 6
        assert next(b for b in buckets if b["bucket"] == "unscored")["count"] == 1
        assert next(b for b in buckets if b["bucket"] == "0.8-1.0")["count"] == 1


if __name__ == "__main__":
    _self_test()
    print("PASS")