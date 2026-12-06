"""Auth request and response shapes. Owner: P2. Not hashed, never part of the chain."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LoginRequest(BaseModel):
    """Two forms (C-059):
      * unit login: unit_id + name + secret (owner password or operator PIN), as before
      * account login: identifier (username or email) + password
    remember_me and channel apply to accounts with a verified email / mobile, which always get
    a one-time code (whichever form they use) before a session is issued."""

    model_config = ConfigDict(extra="forbid")

    unit_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    secret: str | None = Field(default=None, min_length=1, max_length=200)
    identifier: str | None = Field(default=None, min_length=1, max_length=254)
    password: str | None = Field(default=None, min_length=1, max_length=200)
    remember_me: bool = False
    channel: Literal["email", "sms"] = "email"

    @model_validator(mode="after")
    def _one_form(self) -> "LoginRequest":
        unit_form = self.unit_id is not None and self.name is not None and self.secret is not None
        account_form = self.identifier is not None and self.password is not None
        if unit_form == account_form:
            raise ValueError("send either unit_id + name + secret, or identifier + password")
        return self


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: int  # epoch seconds
    role: Literal["owner", "operator"]
    unit_id: str
    user_id: str
    name: str


class OtpChallengeOut(BaseModel):
    """A code was sent. Enter it with the challenge_id; "send again" from resend_after on."""

    otp_required: Literal[True] = True
    challenge_id: str
    purpose: Literal["register_email", "register_mobile", "login", "reset"]
    channel: Literal["email", "sms"]
    destination: str  # masked: s••••a@example.com, +91 ••••••3210
    expires_at: int
    resend_after: int
    other_channel: Literal["email", "sms"] | None = None  # login: the other verified channel
    dev_delivery: bool = False  # True: no provider set up, the code is in the server log (never in prod)


class FactoryInfo(BaseModel):
    factory_id: str  # the unit_id
    factory_name: str
    category: str | None = None
    address: str | None = None
    owner_name: str | None = None
    username: str | None = None
    email: str | None = None  # owners only
    mobile: str | None = None  # owners only


class MeResponse(BaseModel):
    role: Literal["owner", "operator", "buyer"]
    unit_id: str
    user_id: str | None
    name: str | None
    batch_id: str | None  # buyers only
    factory: FactoryInfo | None = None  # staff only (C-059)


CATEGORIES = ("textiles_garments", "packaging", "leather_goods", "ceramics_tiles", "electronics_assembly",
              "metal_parts", "plastics_moulding", "printing", "food_processing", "other")


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    factory_name: str = Field(min_length=2, max_length=200)
    owner_full_name: str = Field(min_length=2, max_length=200)
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=3, max_length=254)
    mobile: str = Field(min_length=8, max_length=24)  # with country code, e.g. +91 98765 43210
    password: str = Field(min_length=1, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)
    address: str = Field(min_length=5, max_length=400)
    category: Literal[CATEGORIES]  # type: ignore[valid-type]


class RegisterResponse(BaseModel):
    registration_id: str
    expires_at: int
    email: OtpChallengeOut
    mobile: OtpChallengeOut


class VerifyContactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registration_id: str = Field(min_length=8, max_length=40)
    code: str = Field(min_length=1, max_length=12)


class RegistrationStatus(BaseModel):
    registration_id: str
    email_verified: bool
    mobile_verified: bool
    activated: bool
    factory_id: str | None = None  # set once both are verified
    factory_name: str
    username: str


class VerifyOtpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_id: str = Field(min_length=8, max_length=40)
    code: str = Field(min_length=1, max_length=12)


class ResetGrant(BaseModel):
    """After the reset code: a 10-minute, single-use permission to set a new password."""

    reset_token: str
    expires_at: int


class ResendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_id: str = Field(min_length=8, max_length=40)
    channel: Literal["email", "sms"] | None = None  # login only: switch to the other channel


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=254)  # username or email
    channel: Literal["email", "sms"] = "email"


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reset_token: str = Field(min_length=10, max_length=2000)
    new_password: str = Field(min_length=1, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)


class Done(BaseModel):
    ok: Literal[True] = True
    message: str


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
