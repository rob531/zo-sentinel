"""Authentication router. Sign-in is Clerk (browser flow + app/clerk_webhook.py).

The password register / login / refresh routes and the OAuth callback stub that
used to live here are retired: nothing in the product called them, and Clerk has
been the only front door since the June cutover. What stays is `/auth/me`, which
reads back the principal of a bearer token the app itself issued.

tests/app/test_legacy_auth_retired.py pins that the retired routes stay unmounted.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .security import get_principal, Principal

router = APIRouter(prefix="/auth", tags=["auth"])


class MeResponse(BaseModel):
    user_id: str
    org_id: str
    role: str


@router.get("/me", response_model=MeResponse)
def me(principal: Principal = Depends(get_principal)):
    return MeResponse(user_id=principal.user_id, org_id=principal.org_id, role=principal.role)
