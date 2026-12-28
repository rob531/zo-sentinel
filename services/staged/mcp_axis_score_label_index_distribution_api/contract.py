from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    from .router import router

    valid_axes = {
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    }

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"),
        ]
    )

    seeded_count = 3
    rows = []
    score_id = 1
    for server_id in ("srv1", "srv2", "srv3"):
        for axis_name, label_index in (
            ("overall_risk", 0),
            ("auth_strength", 1),
        ):
            rows.append(
                McpLlmAxisScore(
                    id=score_id,
                    adapter_sha256="adapter-sha",
                    axis_name=axis_name,
                    label=f"label-{label_index}",
                    label_index=label_index,
                    model_version="model-v1",
                    p_top=0.5,
                    server_id=server_id,
                )
            )
            score_id += 1

    rows.append(
        McpLlmAxisScore(
            id=score_id,
            adapter_sha256="adapter-sha",
            axis_name="not-a-valid-axis",
            label="invalid",
            label_index=0,
            model_version="model-v1",
            p_top=0.5,
            server_id="srv1",
        )
    )
    session.add_all(rows)
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    with TestClient(app) as client:
        response = client.get("/api/axis-scores/label-index-distribution")
        assert response.status_code == 200, response.text

        body = response.json()
        assert "axes" in body, body
        assert len(body["axes"]) == 2, body
        assert all(item["axis_name"] in valid_axes for item in body["axes"]), body
        assert all(item["servers"] == seeded_count for item in body["axes"]), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)