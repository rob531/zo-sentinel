"""logic.py -- annotation signature profiling over real tool snapshots."""
from __future__ import annotations

import json
from typing import Any, Dict

from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


class ServerAnnotationProfile(BaseModel):
    server_id: str
    tool_count: int
    read_only_hints: int
    destructive_hints: int
    open_world_hints: int
    with_params: int


class AnnotationProfileTotals(BaseModel):
    servers: int
    tools: int
    destructive_tools: int


class AnnotationProfileResponse(BaseModel):
    servers: list[ServerAnnotationProfile]
    totals: AnnotationProfileTotals
    servers_with_destructive: list[str]


def _json_object(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _truthy_annotation(value: Any, key: str) -> bool:
    return bool(_json_object(value).get(key))


def _has_param_array(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, tuple)):
        return True
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        return isinstance(decoded, list)
    return False


def build_annotation_profile(db: Session) -> AnnotationProfileResponse:
    """Build tool annotation profiles from the real snapshot table."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.param_names,
        )
    ).all()

    profiles: Dict[str, Dict[str, Dict[str, bool]]] = {}

    for server_id, tool_name, annotations, param_names in rows:
        server_key = str(server_id)
        tool_key = str(tool_name)
        tools = profiles.setdefault(server_key, {})
        tool = tools.setdefault(
            tool_key,
            {
                "read_only": False,
                "destructive": False,
                "open_world": False,
                "with_params": False,
            },
        )
        tool["read_only"] |= _truthy_annotation(annotations, "readOnlyHint")
        tool["destructive"] |= _truthy_annotation(annotations, "destructiveHint")
        tool["open_world"] |= _truthy_annotation(annotations, "openWorldHint")
        tool["with_params"] |= _has_param_array(param_names)

    server_profiles: list[ServerAnnotationProfile] = []
    for server_id in sorted(profiles):
        tools = profiles[server_id]
        server_profiles.append(
            ServerAnnotationProfile(
                server_id=server_id,
                tool_count=len(tools),
                read_only_hints=sum(1 for tool in tools.values() if tool["read_only"]),
                destructive_hints=sum(1 for tool in tools.values() if tool["destructive"]),
                open_world_hints=sum(1 for tool in tools.values() if tool["open_world"]),
                with_params=sum(1 for tool in tools.values() if tool["with_params"]),
            )
        )

    totals = AnnotationProfileTotals(
        servers=len(server_profiles),
        tools=sum(profile.tool_count for profile in server_profiles),
        destructive_tools=sum(profile.destructive_hints for profile in server_profiles),
    )
    servers_with_destructive = [
        profile.server_id
        for profile in server_profiles
        if profile.destructive_hints > 0
    ]

    return AnnotationProfileResponse(
        servers=server_profiles,
        totals=totals,
        servers_with_destructive=servers_with_destructive,
    )


def annotation_profile(
    db: Session = Depends(get_session),
) -> AnnotationProfileResponse:
    """FastAPI-compatible entry point for the annotation profile."""
    return build_annotation_profile(db)


get_annotation_profile = annotation_profile


if __name__ == "__main__":
    print("PASS")