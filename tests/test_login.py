from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient

from app.core.config import get_settings
from tests.helpers import PASSWORD, auth_header, login, register

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


async def test_login_returns_token_and_user(client: AsyncClient) -> None:
    await register(client)
    data = await login(client)

    assert data["status"] == "ok"
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == get_settings().access_token_expiry_minutes * 60
    assert data["user"]["username"] == "nilay"


async def test_email_is_case_insensitive(client: AsyncClient) -> None:
    await register(client)
    res = await client.post(LOGIN, json={"email": "NILAY@example.com", "password": PASSWORD})
    assert res.status_code == 200


async def test_wrong_password_and_unknown_email_look_the_same(client: AsyncClient) -> None:
    await register(client)
    wrong = await client.post(LOGIN, json={"email": "nilay@example.com", "password": "Nope1234!"})
    unknown = await client.post(LOGIN, json={"email": "ghost@example.com", "password": "Nope1234!"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.headers["www-authenticate"] == "Bearer"


async def test_me_with_token(client: AsyncClient) -> None:
    await register(client)
    token = (await login(client))["access_token"]

    res = await client.get(ME, headers=auth_header(token))
    assert res.status_code == 200
    assert res.json()["data"]["email"] == "nilay@example.com"


async def test_me_without_token_is_401(client: AsyncClient) -> None:
    res = await client.get(ME)
    assert res.status_code == 401
    assert res.json()["code"] == "UNAUTHORIZED"


async def test_me_with_tampered_token_is_401(client: AsyncClient) -> None:
    await register(client)
    token = (await login(client))["access_token"]

    res = await client.get(ME, headers=auth_header(token[:-2] + "xx"))
    assert res.status_code == 401


async def test_me_with_expired_token_is_401(client: AsyncClient) -> None:
    await register(client)
    data = await login(client)
    claims = jwt.decode(data["access_token"], options={"verify_signature": False})
    past = datetime.now(UTC) - timedelta(hours=1)
    expired = {**claims, "iat": past, "exp": past}
    token = jwt.encode(expired, get_settings().jwt_secret.get_secret_value(), "HS256")

    res = await client.get(ME, headers=auth_header(token))
    assert res.status_code == 401


async def test_token_with_bad_ids_is_401_not_500(client: AsyncClient) -> None:
    payload = {"sub": "not-an-id", "sid": "also-bad", "type": "access"}
    token = jwt.encode(payload, get_settings().jwt_secret.get_secret_value(), "HS256")

    res = await client.get(ME, headers=auth_header(token))
    assert res.status_code == 401
