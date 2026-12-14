from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.auth import Email, Username

Website = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^(https?://\S+)?$")
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]
Location = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Theme = Literal["light", "dark", "system"]
Language = Literal["en", "es", "fr", "de", "hi"]


class Preferences(BaseModel):
    theme: Theme = "system"
    language: Language = "en"


class Privacy(BaseModel):
    public_profile: bool = True
    show_on_leaderboard: bool = True


class NotificationSettings(BaseModel):
    email_on_attempt: bool = True
    push: bool = False


class MeResponse(BaseModel):
    id: str
    username: str
    email: str
    display_name: str
    avatar_url: str | None
    bio: str
    website: str
    location: str
    is_email_verified: bool
    has_password: bool
    two_factor_enabled: bool
    oauth_providers: list[str]
    preferences: Preferences
    privacy: Privacy
    notifications: NotificationSettings
    created_at: datetime


class PublicProfileResponse(BaseModel):
    username: str
    display_name: str
    avatar_url: str | None
    bio: str
    website: str
    location: str
    created_at: datetime


class ProfileUpdate(BaseModel):
    display_name: DisplayName | None = None
    username: Username | None = None
    bio: Bio | None = None
    website: Website | None = None
    location: Location | None = None


class PreferencesUpdate(BaseModel):
    theme: Theme | None = None
    language: Language | None = None


class PrivacyUpdate(BaseModel):
    public_profile: bool | None = None
    show_on_leaderboard: bool | None = None


class NotificationSettingsUpdate(BaseModel):
    email_on_attempt: bool | None = None
    push: bool | None = None


class UserSettingsUpdate(BaseModel):
    preferences: PreferencesUpdate | None = None
    privacy: PrivacyUpdate | None = None
    notifications: NotificationSettingsUpdate | None = None


class ChangeEmailRequest(BaseModel):
    new_email: Email
    password: str = Field(min_length=1, max_length=128)


class CodeRequest(BaseModel):
    code: Annotated[str, StringConstraints(pattern=r"^\d{6}$")]


class DeleteAccountRequest(BaseModel):
    confirm_email: Email
    password: str = Field(min_length=1, max_length=128)


class ExportResponse(BaseModel):
    download_url: str
    expires_in: int
