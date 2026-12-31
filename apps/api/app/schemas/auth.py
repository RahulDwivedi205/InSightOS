"""Request and response bodies for sign-in, tokens, passwords and email verification."""

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.auth.passwords import MAX_LENGTH, MIN_LENGTH

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


class SignupIn(BaseModel):
    email: str
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)
    display_name: str | None = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return _normalize_email(v)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=MAX_LENGTH)
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class PasswordForgotIn(BaseModel):
    email: str = Field(max_length=320)


class PasswordResetIn(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class EmailVerifyIn(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    email_verified: bool = False
    created_at: datetime
    is_guest: bool = False
    guest_expires_at: datetime | None = None


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
