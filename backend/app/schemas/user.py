"""Schemas for users and invitations (stored in Clerk)."""

from typing import Optional

from pydantic import BaseModel


class UserCreate(BaseModel):
    first_name: str
    last_name: str
    email: str
    password: str
    role: str = "reader"


class UserInvite(BaseModel):
    first_name: str = ""
    last_name: str = ""
    email: str
    role: str = "reader"


class UserUpdateRole(BaseModel):
    role: str


class InvitationResponse(BaseModel):
    id: str
    email_address: str
    status: str
    role: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    created_at: Optional[int] = None


class ClerkUser(BaseModel):
    id: str
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    image_url: Optional[str] = None
    created_at: Optional[int] = None
    last_sign_in_at: Optional[int] = None
