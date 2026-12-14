from typing import Any

from httpx import AsyncClient

from app.core.config import get_settings
from app.integrations import storage
from app.integrations.mailer import outbox

PASSWORD = "Secret123!"
AUTH = "/api/v1/auth"


async def register(client: AsyncClient, username: str = "nilay") -> dict[str, Any]:
    body = {"username": username, "email": f"{username}@example.com", "password": PASSWORD}
    res = await client.post(f"{AUTH}/register", json=body)
    assert res.status_code == 201, res.text
    return res.json()["data"]


async def login(client: AsyncClient, username: str = "nilay") -> dict[str, Any]:
    body = {"email": f"{username}@example.com", "password": PASSWORD}
    res = await client.post(f"{AUTH}/login", json=body)
    assert res.status_code == 200, res.text
    return res.json()["data"]


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def signed_in(client: AsyncClient, username: str = "nilay") -> dict[str, str]:
    await register(client, username)
    data = await login(client, username)
    return auth_header(data["access_token"])


def refresh_cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"refresh_token={token}"}


def last_email_code() -> str:
    return outbox[-1].text.split("Your code is ")[1][:6]


def last_reset_token() -> str:
    return outbox[-1].text.split("/reset-password/")[1].split()[0]


def stored_file(key: str) -> dict[str, Any]:
    return storage.s3_client().get_object(Bucket=get_settings().s3_bucket, Key=key)


def file_exists(key: str) -> bool:
    files = storage.s3_client().list_objects_v2(Bucket=get_settings().s3_bucket, Prefix=key)
    return files.get("KeyCount", 0) > 0
