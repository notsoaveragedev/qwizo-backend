import asyncio
from datetime import UTC, datetime, timedelta

import pyotp
from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from tests.helpers import PASSWORD, auth_header, register

LOGIN = "/api/v1/auth/login"
TWO_FA = "/api/v1/auth/2fa"
CREDENTIALS = {"email": "nilay@example.com", "password": PASSWORD}


def next_code(totp: pyotp.TOTP) -> str:
    return totp.at(datetime.now(UTC) + timedelta(seconds=30))


async def pre_auth_token(client: AsyncClient) -> str:
    data = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]
    client.cookies.clear()
    return data["pre_auth_token"]


async def verify(client: AsyncClient, pre_auth: str, code: str) -> int:
    res = await client.post(f"{TWO_FA}/verify", json={"pre_auth_token": pre_auth, "code": code})
    client.cookies.clear()
    return res.status_code


async def turn_on_2fa(client: AsyncClient) -> tuple[pyotp.TOTP, list[str], dict[str, str]]:
    await register(client)
    token = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]["access_token"]
    client.cookies.clear()
    headers = auth_header(token)

    setup = (await client.post(f"{TWO_FA}/setup", headers=headers)).json()["data"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/qwizo:nilay%40example.com")
    totp = pyotp.TOTP(setup["secret"])

    res = await client.post(f"{TWO_FA}/enable", json={"code": totp.now()}, headers=headers)
    assert res.status_code == 200
    return totp, res.json()["data"]["recovery_codes"], headers


async def test_secret_is_stored_encrypted(client: AsyncClient) -> None:
    totp, _, _ = await turn_on_2fa(client)

    user = await get_db()[COL.users].find_one({"email": CREDENTIALS["email"]})
    assert user is not None
    assert user["two_factor"]["secret"] != totp.secret
    assert "pending_secret" not in user["two_factor"]


async def test_setup_alone_does_not_turn_2fa_on(client: AsyncClient) -> None:
    await register(client)
    token = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]["access_token"]
    await client.post(f"{TWO_FA}/setup", headers=auth_header(token))

    login = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]
    assert login["status"] == "ok"


async def test_login_needs_a_code_once_2fa_is_on(client: AsyncClient) -> None:
    totp, codes, _ = await turn_on_2fa(client)
    assert len(codes) == 10

    res = await client.post(LOGIN, json=CREDENTIALS)
    first = res.json()["data"]
    assert first["status"] == "two_factor_required"
    assert first["access_token"] is None
    assert "set-cookie" not in res.headers

    res = await client.post(
        f"{TWO_FA}/verify",
        json={"pre_auth_token": first["pre_auth_token"], "code": next_code(totp)},
    )
    assert res.status_code == 200
    assert res.json()["data"]["access_token"]


async def test_a_code_works_only_once(client: AsyncClient) -> None:
    totp, _, _ = await turn_on_2fa(client)

    assert await verify(client, await pre_auth_token(client), totp.now()) == 401
    assert await verify(client, await pre_auth_token(client), next_code(totp)) == 200
    assert await verify(client, await pre_auth_token(client), next_code(totp)) == 401


async def test_recovery_code_works_once(client: AsyncClient) -> None:
    _, codes, _ = await turn_on_2fa(client)

    assert await verify(client, await pre_auth_token(client), codes[0]) == 200
    assert await verify(client, await pre_auth_token(client), codes[0]) == 401


async def test_pre_auth_token_is_not_an_access_token(client: AsyncClient) -> None:
    await turn_on_2fa(client)

    res = await client.get("/api/v1/auth/me", headers=auth_header(await pre_auth_token(client)))
    assert res.status_code == 401


async def test_six_wrong_codes_lock_the_account(client: AsyncClient) -> None:
    _, codes, _ = await turn_on_2fa(client)
    pre_auth = await pre_auth_token(client)

    statuses = [await verify(client, pre_auth, "000000") for _ in range(6)]
    assert statuses == [401, 401, 401, 401, 401, 429]
    assert await verify(client, pre_auth, codes[0]) == 429


async def test_correct_password_does_not_reset_the_2fa_counter(client: AsyncClient) -> None:
    await turn_on_2fa(client)
    for _ in range(5):
        await verify(client, await pre_auth_token(client), "000000")

    assert await verify(client, await pre_auth_token(client), "000000") == 429


async def test_wrong_codes_sent_at_once_are_capped(client: AsyncClient) -> None:
    await turn_on_2fa(client)
    pre_auth = await pre_auth_token(client)
    body = {"pre_auth_token": pre_auth, "code": "000000"}

    replies = await asyncio.gather(*(client.post(f"{TWO_FA}/verify", json=body) for _ in range(20)))
    statuses = [res.status_code for res in replies]
    assert statuses.count(401) == 5
    assert statuses.count(429) == 15


async def test_lock_ends_after_15_minutes(client: AsyncClient) -> None:
    _, codes, _ = await turn_on_2fa(client)
    pre_auth = await pre_auth_token(client)
    for _ in range(6):
        await verify(client, pre_auth, "000000")

    past = datetime.now(UTC) - timedelta(seconds=1)
    await get_db()[COL.users].update_one(
        {"email": CREDENTIALS["email"]}, {"$set": {"two_factor.locked_until": past}}
    )
    assert await verify(client, pre_auth, codes[0]) == 200


async def test_wrong_codes_lock_disable_and_recovery_codes(client: AsyncClient) -> None:
    _, codes, headers = await turn_on_2fa(client)
    for _ in range(5):
        res = await client.post(
            f"{TWO_FA}/recovery-codes", json={"code": "0000-0000"}, headers=headers
        )
        assert res.status_code == 400

    res = await client.post(
        f"{TWO_FA}/disable", json={"password": PASSWORD, "code": codes[0]}, headers=headers
    )
    assert res.status_code == 429


async def test_new_recovery_codes_replace_the_old_ones(client: AsyncClient) -> None:
    _, codes, headers = await turn_on_2fa(client)

    res = await client.post(f"{TWO_FA}/recovery-codes", json={"code": codes[0]}, headers=headers)
    assert res.status_code == 200
    assert len(res.json()["data"]["recovery_codes"]) == 10
    assert await verify(client, await pre_auth_token(client), codes[1]) == 401


async def test_disable_needs_password_and_code(client: AsyncClient) -> None:
    _, codes, headers = await turn_on_2fa(client)

    bad = await client.post(
        f"{TWO_FA}/disable", json={"password": "Wrong1234!", "code": codes[0]}, headers=headers
    )
    assert bad.status_code == 400

    ok = await client.post(
        f"{TWO_FA}/disable", json={"password": PASSWORD, "code": codes[1]}, headers=headers
    )
    assert ok.status_code == 200
    login = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]
    assert login["status"] == "ok"


async def test_setup_twice_and_enable_twice_are_refused(client: AsyncClient) -> None:
    totp, _, headers = await turn_on_2fa(client)

    assert (await client.post(f"{TWO_FA}/setup", headers=headers)).status_code == 409
    res = await client.post(f"{TWO_FA}/enable", json={"code": next_code(totp)}, headers=headers)
    assert res.status_code == 409


async def test_recovery_codes_need_2fa_on(client: AsyncClient) -> None:
    await register(client)
    token = (await client.post(LOGIN, json=CREDENTIALS)).json()["data"]["access_token"]

    res = await client.post(
        f"{TWO_FA}/recovery-codes", json={"code": "0000-0000"}, headers=auth_header(token)
    )
    assert res.status_code == 400
    assert res.json()["message"] == "Two-factor authentication is off"
