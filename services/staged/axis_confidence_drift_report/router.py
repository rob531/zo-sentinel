from fastapi import APIRouter, Depends, HTTPException, Query
from inspect import isawaitable
from sqlalchemy.orm import Session

from app.db import get_session
from .logic import confidence_drift


router = APIRouter(prefix="/api", tags=["scoring"])

_VALID_AXIS_NAMES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


@router.get("/scoring/confidence-drift")
async def get_confidence_drift(
    axis_name: str = Query(..., description="Risk axis to report"),
    days: int = Query(30, ge=1, le=365, description="Number of days to include"),
    session: Session = Depends(get_session),
):
    if axis_name not in _VALID_AXIS_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown axis_name: {axis_name}",
        )

    days = max(1, min(365, days))
    result = confidence_drift(session, axis_name, days)
    if isawaitable(result):
        result = await result

    if isinstance(result, dict):
        return result

    return {
        "days": days,
        "axis_name": axis_name,
        "series": result or [],
    }


if __name__ == "__main__":
    print("PASS")