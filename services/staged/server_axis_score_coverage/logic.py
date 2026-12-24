"""Axis-score coverage computation over the real application data layer."""
from __future__ import annotations

from typing import Dict, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


CANONICAL_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

CANONICAL_AXIS_SET = frozenset(CANONICAL_AXES)


def get_axis_score_coverage(db: Session) -> Dict[str, object]:
    """Return registry-wide coverage for the canonical seven-axis score set."""
    registry_rows = db.execute(select(McpServerRegistry.server_id)).all()
    score_rows = db.execute(
        select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name).where(
            McpLlmAxisScore.axis_name.in_(CANONICAL_AXES)
        )
    ).all()

    axes_by_server: Dict[str, Set[str]] = {}
    for server_id, axis_name in score_rows:
        if axis_name in CANONICAL_AXIS_SET:
            axes_by_server.setdefault(server_id, set()).add(axis_name)

    complete = 0
    partial = 0
    unscored = 0
    missing_axis_histogram: Dict[str, int] = {axis: 0 for axis in CANONICAL_AXES}
    incomplete_server_sample: List[Dict[str, object]] = []

    for (server_id,) in registry_rows:
        scored_axes = axes_by_server.get(server_id, set())
        scored_count = len(scored_axes)
        missing = [axis for axis in CANONICAL_AXES if axis not in scored_axes]

        if scored_count == len(CANONICAL_AXES):
            complete += 1
            continue

        if scored_count == 0:
            unscored += 1
        else:
            partial += 1

        for axis in missing:
            missing_axis_histogram[axis] += 1

        incomplete_server_sample.append(
            {
                "server_id": server_id,
                "scored_axes": scored_count,
                "missing": missing,
            }
        )

    incomplete_server_sample.sort(
        key=lambda item: (int(item["scored_axes"]), str(item["server_id"]))
    )

    total_servers = len(registry_rows)
    coverage_pct = (
        float(complete) * 100.0 / total_servers if total_servers else 0.0
    )

    return {
        "total_servers": total_servers,
        "complete": complete,
        "partial": partial,
        "unscored": unscored,
        "coverage_pct": coverage_pct,
        "missing_axis_histogram": missing_axis_histogram,
        "incomplete_server_sample": incomplete_server_sample,
    }


def compute_axis_coverage(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use the computation naming convention."""
    return get_axis_score_coverage(db)


def axis_score_coverage(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use the service naming convention."""
    return get_axis_score_coverage(db)


def _self_test() -> None:
    import uuid
    from contextlib import contextmanager

    from fastapi import APIRouter, Depends, FastAPI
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
    McpLlmAxisScore.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @contextmanager
    def _session_context():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def _override_get_session():
        with _session_context() as session:
            yield session

    def _required_id(model, number: int):
        column = model.__table__.columns["id"]
        python_type = getattr(column.type, "python_type", str)
        if python_type is int:
            return number
        if python_type is uuid.UUID:
            return uuid.uuid4()
        return str(uuid.uuid4())

    with _session_context() as session:
        session.add(
            McpServerRegistry(
                server_id="self-test-complete",
                name="self-test-complete",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="self-test-partial",
                name="self-test-partial",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="self-test-unscored",
                name="self-test-unscored",
            )
        )

        for number, axis_name in enumerate(CANONICAL_AXES, start=1):
            session.add(
                McpLlmAxisScore(
                    id=_required_id(McpLlmAxisScore, number),
                    server_id="self-test-complete",
                    axis_name=axis_name,
                    model_version="self-test",
                )
            )

        for number, axis_name in enumerate(
            CANONICAL_AXES[:3], start=1
        ):
            session.add(
                McpLlmAxisScore(
                    id=_required_id(McpLlmAxisScore, 100 + number),
                    server_id="self-test-partial",
                    axis_name=axis_name,
                    model_version="self-test",
                )
            )

        session.commit()

    router = APIRouter(prefix="/api")

    @router.get("/scores/axis-coverage")
    def _axis_coverage(db: Session = Depends(get_session)):
        return get_axis_score_coverage(db)

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = _override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/scores/axis-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert payload["complete"] == 1
        assert payload["partial"] == 1
        assert payload["unscored"] == 1
        for axis in CANONICAL_AXES[3:]:
            assert axis in payload["missing_axis_histogram"]

    print("PASS")


if __name__ == "__main__":
    _self_test()