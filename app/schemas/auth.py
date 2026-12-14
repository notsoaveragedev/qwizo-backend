import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints


def strong_password(value:str)->str:
    if not re.search(r"[A-Z]",value):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]",value):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not re.search(r"\d",value):
        raise ValueError("Password must contain at least one digit.")
    if not re.search(r"[!@#$%^&*()+\-]",value):
        raise ValueError("Password must contain at least one special character.")
    return value

Password = Annotated[str, Field(min_length=8, max_length=128), AfterValidator(strong_password)]
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=3,
        max_length=20,
        pattern=r"^[a-zA-Z0-9_]+$",
    ),
]
Email = Annotated[EmailStr, AfterValidator(str.lower)]

class RegisterRequest(BaseModel):
    username: Username
    email: Email
    password: Password


class UserResponse(BaseModel):
    id: str
    username: str
    email: str
    display_name: str
    is_email_verified: bool
    created_at: datetime
    
class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)

class LoginResponse(BaseModel):
    status: Literal["ok", "two_factor_required"] = "ok"
    access_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    user: UserResponse | None = None
    pre_auth_token: str | None = None

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int

class SessionResponse(BaseModel):
    id: str
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_active_at: datetime
    is_current: bool


class EmailRequest(BaseModel):
    email: Email


class VerifyEmailRequest(BaseModel):
    email: Email
    code: Annotated[str, StringConstraints(pattern=r"^\d{6}$")]


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    password: Password


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: Password


TwoFactorCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, pattern=r"^(\d{6}|[0-9a-f]{4}-[0-9a-f]{4})$"
    ),
]


class TwoFactorCodeRequest(BaseModel):
    code: TwoFactorCode


class TwoFactorLoginRequest(BaseModel):
    pre_auth_token: str = Field(min_length=1, max_length=2000)
    code: TwoFactorCode


class DisableTwoFactorRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: TwoFactorCode


class TwoFactorSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class RecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]
