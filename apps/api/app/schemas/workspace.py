from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

# Surrounding spaces are dropped before the length check, so "   " is refused as empty.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Role = Literal["owner", "editor", "viewer"]
InviteRole = Literal["editor", "viewer"]


def _check_timezone(v: str) -> str:
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid IANA timezone: {v}") from exc
    return v


class WorkspaceCreate(BaseModel):
    name: Name


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    role: str
    created_at: datetime
    is_demo: bool = False


class StoreCreate(BaseModel):
    workspace_id: UUID
    name: Name
    currency: str = Field(min_length=3, max_length=3, examples=["INR", "USD"])
    timezone: str = Field(min_length=1, max_length=64, examples=["Asia/Kolkata", "UTC"])

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        code = v.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code (e.g., INR, USD).")
        return code

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        return _check_timezone(v)


class StoreUpdate(BaseModel):
    """A partial edit. `version` is the store version the editor last read (or send it as an
    If-Match header): the edit is refused with 409 if someone changed the store since."""

    name: Name | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    version: int | None = Field(default=None, ge=1)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str | None) -> str | None:
        return None if v is None else _check_timezone(v)


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    name: str
    currency: str
    timezone: str
    data_version: int
    version: int
    created_at: datetime
    updated_at: datetime | None = None


class MemberOut(BaseModel):
    user_id: str
    email: str | None
    display_name: str | None
    role: Role
    joined_at: datetime


class RoleUpdate(BaseModel):
    role: Role


class InvitationCreate(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=3, max_length=320)]
    role: InviteRole = "viewer"

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        local, _, domain = v.partition("@")
        if not local or "." not in domain or " " in v:
            raise ValueError("Enter a valid email address.")
        return v


class InvitationOut(BaseModel):
    id: UUID
    workspace_id: UUID
    email: str
    role: InviteRole
    status: Literal["pending", "accepted", "revoked", "expired"]
    expires_at: datetime
    created_at: datetime
    # Only in the response that creates the invitation: the link to share if email isn't set up.
    accept_url: str | None = None


class InvitationAccept(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class InvitationAccepted(BaseModel):
    workspace: WorkspaceOut
    store_id: UUID | None
