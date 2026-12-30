"""Users router — /users endpoints that proxy Clerk Backend API."""

from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.core.auth import require_roles, _extract_role
from app.core.database import engine
from app.core.permissions import ADMIN, PUBLISHER, READER, USER_MANAGE_ROLES, USER_READ_ROLES
from app.schemas.user import ClerkUser, InvitationResponse, UserCreate, UserInvite, UserUpdateRole
from app.services.shared.audit import log_event
from app.services.clerk_users import (
    CLERK_API_BASE,
    clerk_headers,
    fetch_clerk_user,
    get_cached_users,
    invalidate_users_cache,
    parse_clerk_user,
)

router = APIRouter(prefix="/users", tags=["Users"])


def _caller_role(claims: Dict[str, Any]) -> str:
    """Extract the caller's role from JWT claims."""
    return _extract_role(claims) or READER


def _publisher_guard_role(claims: Dict[str, Any], target_role: str) -> None:
    """Raise 403 if a publisher tries to assign or interact with the admin role."""
    caller = _caller_role(claims)
    if caller == PUBLISHER and target_role == ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Publishers cannot assign or interact with the admin role",
        )


def _publisher_guard_user(claims: Dict[str, Any], user_data: Dict[str, Any]) -> None:
    """Raise 403 if a publisher tries to modify/delete an admin user."""
    caller = _caller_role(claims)
    if caller == PUBLISHER:
        user_role = (user_data.get("public_metadata") or {}).get("role", "")
        if user_role == ADMIN:
            raise HTTPException(
                status_code=403,
                detail="Publishers cannot modify admin users",
            )


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=List[ClerkUser])
def list_users(
    _: Dict[str, Any] = Depends(require_roles(USER_READ_ROLES)),
):
    """List all Clerk users (cached for 5 minutes)."""
    return get_cached_users()


@router.post("", response_model=ClerkUser, status_code=201)
def create_user(
    data: UserCreate,
    claims: Dict[str, Any] = Depends(require_roles(USER_MANAGE_ROLES)),
):
    """Create a new Clerk user with a role in public_metadata."""
    _publisher_guard_role(claims, data.role)
    headers = clerk_headers()
    payload = {
        "first_name": data.first_name,
        "last_name": data.last_name,
        "email_address": [data.email],
        "password": data.password,
        "public_metadata": {"role": data.role},
    }

    with httpx.Client(timeout=15) as client:
        resp = client.post(f"{CLERK_API_BASE}/users", headers=headers, json=payload)

    if resp.status_code not in (200, 201):
        detail = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    invalidate_users_cache()
    return parse_clerk_user(resp.json())


@router.post("/invite", response_model=InvitationResponse, status_code=201)
def invite_user(
    data: UserInvite,
    claims: Dict[str, Any] = Depends(require_roles(USER_MANAGE_ROLES)),
):
    """Send a Clerk invitation email with a role in public_metadata."""
    _publisher_guard_role(claims, data.role)
    headers = clerk_headers()
    public_metadata: Dict[str, Any] = {"role": data.role}
    if data.first_name:
        public_metadata["first_name"] = data.first_name
    if data.last_name:
        public_metadata["last_name"] = data.last_name
    payload: Dict[str, Any] = {
        "email_address": data.email,
        "public_metadata": public_metadata,
        "notify": True,
        "ignore_existing": False,
    }

    with httpx.Client(timeout=15) as client:
        resp = client.post(f"{CLERK_API_BASE}/invitations", headers=headers, json=payload)

    if resp.status_code not in (200, 201):
        detail = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    body = resp.json()
    public_metadata = body.get("public_metadata", {}) or {}
    return InvitationResponse(
        id=body["id"],
        email_address=body.get("email_address", data.email),
        status=body.get("status", "pending"),
        role=public_metadata.get("role"),
        first_name=public_metadata.get("first_name"),
        last_name=public_metadata.get("last_name"),
        created_at=body.get("created_at"),
    )


@router.get("/invitations", response_model=List[InvitationResponse])
def list_invitations(
    _: Dict[str, Any] = Depends(require_roles(USER_READ_ROLES)),
):
    """List pending Clerk invitations."""
    headers = clerk_headers()

    with httpx.Client(timeout=15) as client:
        resp = client.get(
            f"{CLERK_API_BASE}/invitations",
            headers=headers,
            params={"status": "pending", "limit": 100},
        )

    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)

    raw = resp.json()
    # Clerk may return a plain array or a dict with a "data" key
    invitations = raw.get("data", raw) if isinstance(raw, dict) else raw
    results: List[InvitationResponse] = []
    for inv in invitations:
        public_metadata = inv.get("public_metadata", {}) or {}
        results.append(InvitationResponse(
            id=inv["id"],
            email_address=inv.get("email_address", ""),
            status=inv.get("status", "pending"),
            role=public_metadata.get("role"),
            first_name=public_metadata.get("first_name"),
            last_name=public_metadata.get("last_name"),
            created_at=inv.get("created_at"),
        ))
    return results


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: str,
    _: Dict[str, Any] = Depends(require_roles(USER_MANAGE_ROLES)),
):
    """Revoke a pending Clerk invitation."""
    headers = clerk_headers()

    with httpx.Client(timeout=15) as client:
        resp = client.post(f"{CLERK_API_BASE}/invitations/{invitation_id}/revoke", headers=headers)

    if resp.status_code not in (200, 204):
        detail = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return None


@router.patch("/{user_id}/role", response_model=ClerkUser)
def update_user_role(
    user_id: str,
    data: UserUpdateRole,
    claims: Dict[str, Any] = Depends(require_roles(USER_MANAGE_ROLES)),
):
    """Update a Clerk user's public_metadata role."""
    # Publisher cannot set role to admin
    _publisher_guard_role(claims, data.role)

    headers = clerk_headers()

    # Publisher cannot modify admins: the target must be loaded before any change.
    existing_user = fetch_clerk_user(user_id, headers)
    _publisher_guard_user(claims, existing_user)
    old_role = (existing_user.get("public_metadata") or {}).get("role")

    payload = {"public_metadata": {"role": data.role}}

    with httpx.Client(timeout=15) as client:
        resp = client.patch(f"{CLERK_API_BASE}/users/{user_id}", headers=headers, json=payload)

    if resp.status_code != 200:
        detail = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    invalidate_users_cache()
    with Session(engine) as session:
        log_event(
            session=session,
            actor={"sub": claims.get("sub"), "role": _extract_role(claims)},
            entity_type="user_role",
            entity_id=str(user_id),
            action="user.role_changed",
            payload={"from": old_role, "to": data.role},
        )
        session.commit()
    return parse_clerk_user(resp.json())


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: str,
    claims: Dict[str, Any] = Depends(require_roles(USER_MANAGE_ROLES)),
):
    """Delete a Clerk user."""
    headers = clerk_headers()

    # Publisher cannot delete admin users: the target must be loaded to check.
    if _caller_role(claims) == PUBLISHER:
        _publisher_guard_user(claims, fetch_clerk_user(user_id, headers))

    with httpx.Client(timeout=15) as client:
        resp = client.delete(f"{CLERK_API_BASE}/users/{user_id}", headers=headers)

    if resp.status_code not in (200, 204):
        detail = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(status_code=resp.status_code, detail=detail)

    invalidate_users_cache()
    return None
