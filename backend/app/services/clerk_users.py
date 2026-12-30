"""Clerk users: access to the Clerk API and cached list of users."""

import os
import threading
import time
from typing import Any, Dict, List

import httpx

from app.exceptions import ExternalServiceError, NotConfiguredError, NotFoundError
from app.schemas.user import ClerkUser

CLERK_API_BASE = "https://api.clerk.com/v1"

_users_cache: Dict[str, Any] = {"data": None, "fetched_at": 0.0}
_users_cache_lock = threading.Lock()
USERS_CACHE_TTL = 300  # 5 minutes


def get_clerk_secret_key() -> str:
    """Return the Clerk secret key from environment variables."""
    key = os.getenv("CLERK_SECRET_KEY", "").strip()
    if not key:
        raise NotConfiguredError("CLERK_SECRET_KEY is not configured")
    return key


def clerk_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {get_clerk_secret_key()}",
        "Content-Type": "application/json",
    }


def parse_clerk_user(user: Dict[str, Any]) -> ClerkUser:
    """Extract relevant fields from a Clerk user object."""
    emails = user.get("email_addresses", [])
    primary_email = None
    primary_id = user.get("primary_email_address_id")
    for em in emails:
        if em.get("id") == primary_id:
            primary_email = em.get("email_address")
            break
    if not primary_email and emails:
        primary_email = emails[0].get("email_address")

    public_metadata = user.get("public_metadata", {}) or {}

    return ClerkUser(
        id=user["id"],
        username=user.get("username"),
        first_name=user.get("first_name"),
        last_name=user.get("last_name"),
        email=primary_email,
        role=public_metadata.get("role"),
        image_url=user.get("image_url"),
        created_at=user.get("created_at"),
        last_sign_in_at=user.get("last_sign_in_at"),
    )


def fetch_clerk_user(user_id: str, headers: Dict[str, str]) -> Dict[str, Any]:
    """Load a Clerk user. Fails closed: raises instead of returning partial data.

    Permission checks depend on the target's role, so an unreachable Clerk API
    must block the action rather than skip the check.
    """
    try:
        with httpx.Client(timeout=15) as client:
            resp = client.get(f"{CLERK_API_BASE}/users/{user_id}", headers=headers)
    except httpx.HTTPError as exc:
        raise ExternalServiceError("Could not verify the target user") from exc
    if resp.status_code == 404:
        raise NotFoundError("User not found")
    if resp.status_code != 200:
        raise ExternalServiceError("Could not verify the target user")
    return resp.json()


def _fetch_all_clerk_users() -> List[ClerkUser]:
    """Fetch every user from Clerk, paginating as needed."""
    headers = clerk_headers()
    raw_users: List[Dict[str, Any]] = []
    offset = 0
    limit = 100

    while True:
        with httpx.Client(timeout=15) as client:
            resp = client.get(
                f"{CLERK_API_BASE}/users",
                headers=headers,
                params={"limit": limit, "offset": offset, "order_by": "-created_at"},
            )
        if resp.status_code != 200:
            raise ExternalServiceError(resp.text, upstream_status=resp.status_code)
        batch = resp.json()
        if not batch:
            break
        raw_users.extend(batch)
        if len(batch) < limit:
            break
        offset += limit

    return [parse_clerk_user(u) for u in raw_users]


def get_cached_users() -> List[ClerkUser]:
    """Return cached user list, refreshing from Clerk if stale."""
    now = time.time()
    with _users_cache_lock:
        if _users_cache["data"] is not None and now - _users_cache["fetched_at"] < USERS_CACHE_TTL:
            return _users_cache["data"]

    users = _fetch_all_clerk_users()
    with _users_cache_lock:
        _users_cache["data"] = users
        _users_cache["fetched_at"] = time.time()
    return users


def invalidate_users_cache() -> None:
    """Clear the cached user list so the next request fetches fresh data."""
    with _users_cache_lock:
        _users_cache["data"] = None
        _users_cache["fetched_at"] = 0.0
