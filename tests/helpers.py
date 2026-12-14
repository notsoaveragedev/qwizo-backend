from typing import Any

from httpx import AsyncClient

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


def refresh_cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"refresh_token={token}"}


def last_email_code() -> str:
    return outbox[-1].text.split("Your code is ")[1][:6]


def last_reset_token() -> str:
    return outbox[-1].text.split("/reset-password/")[1].split()[0]
