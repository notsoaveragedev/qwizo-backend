from functools import lru_cache
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore", env_ignore_empty=True)

    env: Literal["development", "production"] = "development"
    api_prefix: str = "/api/v1"
    mongo_uri: SecretStr = Field(min_length=1)
    mongo_name: str
    cors_origins: list[str] = ["http://localhost:3000"]
    port: int = 8001
    host: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    jwt_secret: SecretStr = Field(min_length=32)
    access_token_expiry_minutes: int = 30
    jwt_algorithm: Literal["HS256"] = "HS256"
    refresh_token_ttl_days: int = 30
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    email_from: str = "qwizo <no-reply@qwizo.app>"
    frontend_url: str = "http://localhost:3000"
    aws_access_key_id: SecretStr = Field(min_length=1)
    aws_secret_access_key: SecretStr = Field(min_length=1)
    aws_region: str
    s3_bucket: str
    totp_encryption_key: SecretStr = Field(min_length=44)

    @field_validator("totp_encryption_key")
    @classmethod
    def check_totp_key(cls, key: SecretStr) -> SecretStr:
        Fernet(key.get_secret_value())
        return key

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @model_validator(mode="after")
    def check_settings(self) -> "Settings":
        if self.is_production and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true in production")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("COOKIE_SAMESITE=none needs COOKIE_SECURE=true")
        if self.is_production and self.smtp_password is None:
            raise ValueError("SMTP_PASSWORD is required in production")
        if self.smtp_password is not None and not self.smtp_username:
            raise ValueError("SMTP_USERNAME is required when SMTP_PASSWORD is set")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
