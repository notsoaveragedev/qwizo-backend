import re
from datetime import datetime
from typing import Annotated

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
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse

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
