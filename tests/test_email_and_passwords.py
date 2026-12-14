from httpx import AsyncClient

from app.integrations.mailer import outbox
from tests.helpers import (
    PASSWORD,
    auth_header,
    last_email_code,
    last_reset_token,
    login,
    register,
)

AUTH = "/api/v1/auth"
EMAIL = "nilay@example.com"
NEW_PASSWORD = "NewSecret456!"


def wrong_code(code: str) -> str:
    return "000000" if code != "000000" else "111111"


async def test_register_sends_a_code_and_verify_works(client: AsyncClient) -> None:
    await register(client)

    body = {"email": EMAIL, "code": last_email_code()}
    res = await client.post(f"{AUTH}/verify-email", json=body)
    assert res.status_code == 200

    data = await login(client)
    assert data["user"]["is_email_verified"] is True


async def test_code_works_only_once(client: AsyncClient) -> None:
    await register(client)
    code = last_email_code()

    await client.post(f"{AUTH}/verify-email", json={"email": EMAIL, "code": code})
    again = await client.post(f"{AUTH}/verify-email", json={"email": EMAIL, "code": code})
    assert again.status_code == 400


async def test_wrong_code_is_400_and_locks_after_5_tries(client: AsyncClient) -> None:
    await register(client)
    code = last_email_code()

    for _ in range(5):
        res = await client.post(
            f"{AUTH}/verify-email", json={"email": EMAIL, "code": wrong_code(code)}
        )
        assert res.status_code == 400

    res = await client.post(f"{AUTH}/verify-email", json={"email": EMAIL, "code": code})
    assert res.status_code == 400


async def test_code_with_5_digits_is_422(client: AsyncClient) -> None:
    res = await client.post(f"{AUTH}/verify-email", json={"email": EMAIL, "code": "12345"})
    assert res.status_code == 422


async def test_resend_has_a_cooldown_and_hides_unknown_emails(client: AsyncClient) -> None:
    await register(client)
    sent = len(outbox)

    res = await client.post(f"{AUTH}/resend-verification", json={"email": EMAIL})
    assert res.status_code == 200
    assert len(outbox) == sent

    ghost = await client.post(f"{AUTH}/resend-verification", json={"email": "x@example.com"})
    assert ghost.json()["message"] == res.json()["message"]


async def test_forgot_and_reset_password(client: AsyncClient) -> None:
    await register(client)
    old_access = (await login(client))["access_token"]

    res = await client.post(f"{AUTH}/forgot-password", json={"email": EMAIL})
    assert res.status_code == 200
    token = last_reset_token()

    res = await client.post(
        f"{AUTH}/reset-password", json={"token": token, "password": NEW_PASSWORD}
    )
    assert res.status_code == 200

    again = await client.post(
        f"{AUTH}/reset-password", json={"token": token, "password": NEW_PASSWORD}
    )
    assert again.status_code == 400

    assert (await client.get(f"{AUTH}/me", headers=auth_header(old_access))).status_code == 401
    old = await client.post(f"{AUTH}/login", json={"email": EMAIL, "password": PASSWORD})
    assert old.status_code == 401
    new = await client.post(f"{AUTH}/login", json={"email": EMAIL, "password": NEW_PASSWORD})
    assert new.status_code == 200


async def test_only_the_newest_reset_link_works(client: AsyncClient) -> None:
    await register(client)
    await client.post(f"{AUTH}/forgot-password", json={"email": EMAIL})
    old_token = last_reset_token()
    await client.post(f"{AUTH}/forgot-password", json={"email": EMAIL})

    res = await client.post(
        f"{AUTH}/reset-password", json={"token": old_token, "password": NEW_PASSWORD}
    )
    assert res.status_code == 400


async def test_forgot_password_same_reply_for_unknown_email(client: AsyncClient) -> None:
    await register(client)
    sent = len(outbox)

    known = await client.post(f"{AUTH}/forgot-password", json={"email": EMAIL})
    unknown = await client.post(f"{AUTH}/forgot-password", json={"email": "ghost@example.com"})

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(outbox) == sent + 1


async def test_change_password_keeps_current_session_only(client: AsyncClient) -> None:
    await register(client)
    this_device = (await login(client))["access_token"]
    other_device = (await login(client))["access_token"]

    wrong = await client.post(
        f"{AUTH}/change-password",
        json={"current_password": "Wrong1234!", "new_password": NEW_PASSWORD},
        headers=auth_header(this_device),
    )
    assert wrong.status_code == 400

    res = await client.post(
        f"{AUTH}/change-password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        headers=auth_header(this_device),
    )
    assert res.status_code == 200
    assert (await client.get(f"{AUTH}/me", headers=auth_header(this_device))).status_code == 200
    assert (await client.get(f"{AUTH}/me", headers=auth_header(other_device))).status_code == 401
