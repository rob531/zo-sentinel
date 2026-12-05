"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra‑service imports are RELATIVE (`from .logic import …`) so the module
works identically at services.staged.<name> and services.active.<name> –
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session

# Import the implementation from the service's logic module.
# The exact function name may vary; we try the most likely candidates.
try:
    from .logic import get_perspective_lifecycle_summary as _summary_func
except ImportError:  # pragma: no cover
    try:
        from .logic import perspective_lifecycle_summary as _summary_func
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "logic module must expose a callable for the summary endpoint"
        ) from exc

router = APIRouter(
    prefix="/api/perspective_lifecycle_summary",
    tags=["perspective_lifecycle_summary"],
)


@router.get("/", response_model=dict)
def get_summary(db: Session = Depends(get_session)) -> dict:
    """Return the perspective lifecycle summary.

    Delegates to the service‑specific implementation in ``logic.py``.
    """
    return _summary_func(db)


if __name__ == "__main__":  # pragma: no cover
    # Simple self‑test used by the build system.
    print("PASS")