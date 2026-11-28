"""Auth request and response shapes. Owner: P2. Not hashed, never part of the chain."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    """Owners send their password as `secret`, operators their PIN."""

    model_config = ConfigDict(extra="forbid")

    unit_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    secret: str = Field(min_length=1, max_length=200)


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: int  # epoch seconds
    role: Literal["owner", "operator"]
    unit_id: str
    user_id: str
    name: str


class MeResponse(BaseModel):
    role: Literal["owner", "operator", "buyer"]
    unit_id: str
    user_id: str | None
    name: str | None
    batch_id: str | None  # buyers only


class OperatorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    pin: str = Field(min_length=4, max_length=8)


class UserOut(BaseModel):
    user_id: str
    name: str
    role: Literal["owner", "operator"]
    active: bool


class BuyerLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    buyer_label: str | None = Field(default=None, max_length=200)  # e.g. "ACME QA team"
    ttl_hours: int = Field(default=24 * 14, ge=1, le=24 * 30)


class BuyerLinkOut(BaseModel):
    jti: str
    batch_id: str
    buyer_label: str | None
    expires_at: int
    revoked: bool
    token: str | None = None  # only returned once, at creation
