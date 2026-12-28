"""logic.py -- the service's data/computation layer for MCP parameter density."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpToolListSnapshot


def _tool_count_bucket(tool_count: int) -> str:
    if tool_count <= 0:
        return "0_tools"
    if tool_count <= 3:
        return "1_3_tools"
    if tool_count <= 10:
        return "4_10_tools"
    return "11_plus_tools"


def _param_density_band(avg_param_count: float) -> str:
    if avg_param_count <= 0:
        return "none"
    if avg_param_count < 2:
        return "low"
    if avg_param_count <= 5:
        return "medium"
    return "high"


def _param_count_expression():
    """Return a portable parameter count for JSON list values."""
    array_length = func.json_array_length(McpToolListSnapshot.param_names)
    return func.coalesce(
        case(
            (
                func.json_type(McpToolListSnapshot.param_names) == "array",
                array_length,
            ),
            else_=0,
        ),
        0,
    )


def list_param_density(db: Session) -> List[Dict[str, Any]]:
    """Return parameter-density rows for servers with tool snapshots."""
    param_count = _param_count_expression()
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            func.count(func.distinct(McpToolListSnapshot.tool_name)),
            func.avg(param_count),
            func.max(param_count),
        )
        .join(
            McpToolListSnapshot,
            McpToolListSnapshot.server_id == McpServerRegistry.server_id,
        )
        .group_by(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
    ).all()

    output: List[Dict[str, Any]] = []
    for server_id, name, registry_source, risk_tier, tool_count, avg_count, max_count in rows:
        tool_count = int(tool_count or 0)
        avg_param_count = float(avg_count or 0)
        max_param_count = int(max_count or 0)
        output.append(
            {
                "server_id": server_id,
                "name": name,
                "registry_source": registry_source,
                "risk_tier": risk_tier,
                "tool_count": tool_count,
                "tool_count_bucket": _tool_count_bucket(tool_count),
                "avg_param_count": avg_param_count,
                "max_param_count": max_param_count,
                "param_density_band": _param_density_band(avg_param_count),
            }
        )
    return output


def build_param_density_profile(db: Session) -> Dict[str, Any]:
    """Build the complete parameter-density response envelope."""
    servers = list_param_density(db)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(servers),
        "servers": servers,
    }


def get_param_density_profile(db: Session) -> Dict[str, Any]:
    """Alias for the complete parameter-density profile."""
    return build_param_density_profile(db)


def fetch_param_density_profile(db: Session) -> Dict[str, Any]:
    """Alias for the complete parameter-density profile."""
    return build_param_density_profile(db)


def get_param_density_server(db: Session, server_id: str) -> Optional[Dict[str, Any]]:
    """Return one server's parameter-density row, or None when absent."""
    for row in list_param_density(db):
        if str(row["server_id"]) == str(server_id):
            return row
    return None


def get_param_density_by_server_id(
    db: Session, server_id: str
) -> Optional[Dict[str, Any]]:
    """Alias for looking up one server's parameter-density row."""
    return get_param_density_server(db, server_id)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(engine)
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    db = TestingSession()
    db.add_all(
        [
            McpServerRegistry(
                server_id="five-tools",
                name="Five Tools",
                registry_source="test",
                risk_tier="medium",
            ),
            McpServerRegistry(
                server_id="two-tools",
                name="Two Tools",
                registry_source="test",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="empty",
                name="Empty",
                registry_source="test",
                risk_tier="low",
            ),
        ]
    )
    db.flush()

    for index in range(5):
        db.add(
            McpToolListSnapshot(
                id=index + 1,
                server_id="five-tools",
                read_date=date.today(),
                tool_name=f"tool_{index}",
                param_names=["a", "b"],
            )
        )
    for index in range(2):
        db.add(
            McpToolListSnapshot(
                id=index + 101,
                server_id="two-tools",
                read_date=date.today(),
                tool_name=f"wide_tool_{index}",
                param_names=["a", "b", "c", "d", "e", "f"],
            )
        )
    db.commit()

    that_app = FastAPI()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/param-density")
    def param_density_endpoint(db: Session = Depends(get_session)):
        return build_param_density_profile(db)

    profile = build_param_density_profile(db)
    by_id = {row["server_id"]: row for row in profile["servers"]}
    assert by_id["five-tools"]["tool_count"] == 5
    assert by_id["five-tools"]["tool_count_bucket"] == "4_10_tools"
    assert by_id["five-tools"]["param_density_band"] == "medium"
    assert by_id["two-tools"]["param_density_band"] == "high"
    assert "empty" not in by_id
    print("PASS")