from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.integrations.mailer import outbox

URL = "/api/v1/auth/register"
VALID = {"username": "Nilay_01", "email": "Nilay@Example.com", "password": "Secret123!"}


async def test_register_creates_user(client: AsyncClient) -> None:
    res = await client.post(URL, json=VALID)

    assert res.status_code == 201
    user = res.json()["data"]
    assert user["username"] == "nilay_01"
    assert user["email"] == "nilay@example.com"
    assert user["is_email_verified"] is False
    assert "password_hash" not in user


async def test_password_is_hashed(client: AsyncClient) -> None:
    await client.post(URL, json=VALID)

    saved = await get_db()[COL.users].find_one({"email": "nilay@example.com"})
    assert saved is not None
    assert saved["password_hash"].startswith("$argon2id$")


async def test_register_sends_a_verification_code(client: AsyncClient) -> None:
    await client.post(URL, json=VALID)

    assert outbox[-1].to == "nilay@example.com"
    assert "Your code is " in outbox[-1].text


async def test_duplicate_email_is_409(client: AsyncClient) -> None:
    await client.post(URL, json=VALID)
    res = await client.post(URL, json={**VALID, "username": "someone_else"})

    assert res.status_code == 409
    assert res.json()["details"] == {"field": "email"}


async def test_duplicate_username_is_409(client: AsyncClient) -> None:
    await client.post(URL, json=VALID)
    res = await client.post(URL, json={**VALID, "email": "other@example.com"})

    assert res.status_code == 409
    assert res.json()["details"] == {"field": "username"}


async def test_weak_password_is_422(client: AsyncClient) -> None:
    res = await client.post(URL, json={**VALID, "password": "short"})

    assert res.status_code == 422
    body = res.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "password" in body["details"]["fields"]


async def test_password_without_special_character_is_422(client: AsyncClient) -> None:
    res = await client.post(URL, json={**VALID, "password": "Secret123"})

    assert res.status_code == 422
    assert res.json()["details"]["fields"]["password"] == [
        "Password must contain at least one special character."
    ]


async def test_broken_json_is_400(client: AsyncClient) -> None:
    res = await client.post(URL, content="{bad json", headers={"Content-Type": "application/json"})

    assert res.status_code == 400
    assert res.json()["code"] == "INVALID_JSON"
