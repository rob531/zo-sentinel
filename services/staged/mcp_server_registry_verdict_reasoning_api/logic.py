"""Logic for registry verdict-reasoning coverage audits."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def _reasoning_present() -> Any:
    """Return a portable expression for non-empty verdict reasoning."""
    return func.length(
        func.trim(func.coalesce(McpServerRegistry.verdict_reasoning, ""))
    ) > 0


def verdict_reasoning_coverage(db: Session) -> Dict[str, Any]:
    """Compute verdict-reasoning coverage across the registry."""
    total = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry)
        ).scalar_one()
    )

    with_reasoning = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(_reasoning_present())
        ).scalar_one()
    )

    missing_confidence = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(McpServerRegistry.confidence.is_(None))
        ).scalar_one()
    )

    grouped = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count(),
            func.sum(case((_reasoning_present(), 1), else_=0)),
        )
        .group_by(McpServerRegistry.verdict)
    ).all()

    by_verdict = [
        {
            "verdict": verdict if verdict is not None else "unknown",
            "count": int(count),
            "with_reasoning": int(reasoning_count or 0),
        }
        for verdict, count, reasoning_count in grouped
    ]
    by_verdict.sort(key=lambda item: item["verdict"])

    return {
        "total": total,
        "with_reasoning": with_reasoning,
        "without_reasoning": total - with_reasoning,
        "missing_confidence": missing_confidence,
        "coverage_ratio": (with_reasoning / total) if total else 0.0,
        "by_verdict": by_verdict,
    }


def get_verdict_reasoning_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the registry coverage computation."""
    return verdict_reasoning_coverage(db)


def compute_verdict_reasoning_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the registry coverage computation."""
    return verdict_reasoning_coverage(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="coverage-1",
                    name="Coverage One",
                    registry_source="test",
                    url="https://example.test/one",
                    verdict="approved",
                    verdict_reasoning="Meets the registry requirements.",
                    confidence=0.9,
                ),
                McpServerRegistry(
                    server_id="coverage-2",
                    name="Coverage Two",
                    registry_source="test",
                    url="https://example.test/two",
                    verdict="approved",
                    verdict_reasoning="",
                    confidence=0.8,
                ),
                McpServerRegistry(
                    server_id="coverage-3",
                    name="Coverage Three",
                    registry_source="test",
                    url="https://example.test/three",
                    verdict="review",
                    verdict_reasoning=None,
                    confidence=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/verdict-reasoning-coverage")
    def coverage_endpoint(session: Session = Depends(get_session)):
        return verdict_reasoning_coverage(session)

    response = TestClient(test_app).get(
        "/api/registry/verdict-reasoning-coverage"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 3
    assert payload["without_reasoning"] == 2
    assert 0 <= payload["coverage_ratio"] <= 1
    print("PASS")