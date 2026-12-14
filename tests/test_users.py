import io
import json
from urllib.parse import parse_qs, urlparse

from httpx import AsyncClient
from PIL import Image

from app.core.collections import COL
from app.core.db import get_db
from app.integrations import storage
from app.integrations.mailer import outbox
from tests.helpers import (
    PASSWORD,
    file_exists,
    last_email_code,
    register,
    signed_in,
    stored_file,
)

ME = "/api/v1/users/me"
DELETE_BODY = {"confirm_email": "nilay@example.com", "password": PASSWORD}


def png_bytes(size: tuple[int, int] = (600, 400)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, "orange").save(output, format="PNG")
    return output.getvalue()


async def test_me_has_defaults(client: AsyncClient) -> None:
    headers = await signed_in(client)
    me = (await client.get(ME, headers=headers)).json()["data"]

    assert me["preferences"] == {"theme": "system", "language": "en"}
    assert me["privacy"] == {"public_profile": True, "show_on_leaderboard": True}
    assert me["has_password"] is True
    assert me["two_factor_enabled"] is False
    assert me["avatar_url"] is None


async def test_update_profile_changes_only_sent_fields(client: AsyncClient) -> None:
    headers = await signed_in(client)

    res = await client.patch(ME, json={"bio": "I love quizzes"}, headers=headers)
    assert res.status_code == 200
    me = res.json()["data"]
    assert me["bio"] == "I love quizzes"
    assert me["display_name"] == "nilay"


async def test_username_taken_is_409_and_bad_website_is_422(client: AsyncClient) -> None:
    await register(client, "alice")
    headers = await signed_in(client, "bob")

    taken = await client.patch(ME, json={"username": "Alice"}, headers=headers)
    assert taken.status_code == 409
    assert taken.json()["details"] == {"field": "username"}

    bad = await client.patch(ME, json={"website": "javascript:alert(1)"}, headers=headers)
    assert bad.status_code == 422


async def test_changing_privacy_keeps_preferences(client: AsyncClient) -> None:
    headers = await signed_in(client)
    res = await client.patch(
        f"{ME}/settings",
        json={"privacy": {"public_profile": False, "show_on_leaderboard": False}},
        headers=headers,
    )
    assert res.json()["data"]["privacy"]["public_profile"] is False
    assert res.json()["data"]["preferences"]["theme"] == "system"


async def test_changing_one_privacy_switch_keeps_the_other(client: AsyncClient) -> None:
    headers = await signed_in(client)
    hide_from_leaderboard = {"privacy": {"show_on_leaderboard": False}}
    await client.patch(f"{ME}/settings", json=hide_from_leaderboard, headers=headers)

    res = await client.patch(
        f"{ME}/settings", json={"privacy": {"public_profile": False}}, headers=headers
    )
    assert res.json()["data"]["privacy"] == {"public_profile": False, "show_on_leaderboard": False}


async def test_avatar_is_resized_to_webp(client: AsyncClient) -> None:
    headers = await signed_in(client)
    files = {"file": ("me.png", png_bytes(), "image/png")}

    res = await client.post(f"{ME}/avatar", files=files, headers=headers)
    assert res.status_code == 200
    url = res.json()["data"]["avatar_url"]
    assert url.startswith(storage.public_url("avatars/"))
    assert url.endswith(".webp")

    saved = stored_file(storage.key_from_url(url))
    assert saved["ContentType"] == "image/webp"
    assert saved["CacheControl"] == storage.CACHE_FOREVER
    assert Image.open(io.BytesIO(saved["Body"].read())).size == (256, 171)

    second = await client.post(f"{ME}/avatar", files=files, headers=headers)
    new_url = second.json()["data"]["avatar_url"]
    assert new_url != url
    assert not file_exists(storage.key_from_url(url))
    assert file_exists(storage.key_from_url(new_url))


async def test_avatar_rejects_non_images(client: AsyncClient) -> None:
    headers = await signed_in(client)
    files = {"file": ("evil.png", b"<script>alert(1)</script>", "image/png")}

    res = await client.post(f"{ME}/avatar", files=files, headers=headers)
    assert res.status_code == 400


async def test_avatar_over_2_mb_is_400(client: AsyncClient) -> None:
    headers = await signed_in(client)
    files = {"file": ("big.png", b"0" * (3 * 1024 * 1024), "image/png")}

    res = await client.post(f"{ME}/avatar", files=files, headers=headers)
    assert res.status_code == 400
    assert res.json()["message"] == "Avatar must be 2 MB or smaller"


async def test_huge_bodies_are_refused_before_reading(client: AsyncClient) -> None:
    headers = await signed_in(client)
    files = {"file": ("big.png", b"0" * (6 * 1024 * 1024), "image/png")}

    res = await client.post(f"{ME}/avatar", files=files, headers=headers)
    assert res.status_code == 413


async def test_bad_content_length_is_400(client: AsyncClient) -> None:
    res = await client.get("/health", headers={"Content-Length": "abc"})
    assert res.status_code == 400
    assert res.json()["code"] == "BAD_REQUEST"


async def test_change_email_with_code(client: AsyncClient) -> None:
    headers = await signed_in(client)
    res = await client.post(
        f"{ME}/email", json={"new_email": "new@example.com", "password": PASSWORD}, headers=headers
    )
    assert res.status_code == 200
    assert outbox[-1].to == "new@example.com"

    done = await client.post(
        f"{ME}/email/verify", json={"code": last_email_code()}, headers=headers
    )
    me = done.json()["data"]
    assert me["email"] == "new@example.com"
    assert me["is_email_verified"] is True
    assert outbox[-1].to == "nilay@example.com"


async def test_change_email_needs_the_right_password(client: AsyncClient) -> None:
    headers = await signed_in(client)
    res = await client.post(
        f"{ME}/email",
        json={"new_email": "new@example.com", "password": "Wrong1234!"},
        headers=headers,
    )
    assert res.status_code == 400
    assert res.json()["details"] == {"field": "password"}


async def test_change_email_to_a_taken_email_is_409(client: AsyncClient) -> None:
    await register(client, "alice")
    headers = await signed_in(client)
    res = await client.post(
        f"{ME}/email",
        json={"new_email": "alice@example.com", "password": PASSWORD},
        headers=headers,
    )
    assert res.status_code == 409


async def test_change_email_has_a_cooldown(client: AsyncClient) -> None:
    headers = await signed_in(client)
    body = {"new_email": "new@example.com", "password": PASSWORD}

    assert (await client.post(f"{ME}/email", json=body, headers=headers)).status_code == 200
    again = await client.post(f"{ME}/email", json=body, headers=headers)
    assert again.status_code == 400


async def test_public_profile_respects_privacy(client: AsyncClient) -> None:
    headers = await signed_in(client)
    profile = await client.get("/api/v1/users/nilay")
    assert profile.status_code == 200
    assert "email" not in profile.json()["data"]

    await client.patch(
        f"{ME}/settings", json={"privacy": {"public_profile": False}}, headers=headers
    )
    assert (await client.get("/api/v1/users/nilay")).status_code == 404


async def test_delete_account(client: AsyncClient) -> None:
    headers = await signed_in(client)

    wrong = await client.request(
        "DELETE", ME, json={**DELETE_BODY, "confirm_email": "x@example.com"}, headers=headers
    )
    assert wrong.status_code == 400

    res = await client.request("DELETE", ME, json=DELETE_BODY, headers=headers)
    assert res.status_code == 200
    assert (await client.get(ME, headers=headers)).status_code == 401
    login = await client.post(
        "/api/v1/auth/login", json={"email": "nilay@example.com", "password": PASSWORD}
    )
    assert login.status_code == 401
    assert (await client.get("/api/v1/users/nilay")).status_code == 404


async def test_deleted_account_frees_email_and_username(client: AsyncClient) -> None:
    headers = await signed_in(client)
    await client.request("DELETE", ME, json=DELETE_BODY, headers=headers)

    again = await register(client)
    assert again["username"] == "nilay"


async def test_export_gives_a_private_signed_download_link(client: AsyncClient) -> None:
    headers = await signed_in(client)

    res = await client.post(f"{ME}/export", headers=headers)
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["expires_in"] == 300

    link = urlparse(data["download_url"])
    query = parse_qs(link.query)
    assert "X-Amz-Signature" in query
    assert query["X-Amz-Expires"] == ["300"]
    assert query["response-content-disposition"] == ['attachment; filename="qwizo-export.json"']

    user = await get_db()[COL.users].find_one({"username": "nilay"})
    assert user is not None
    key = link.path.removeprefix("/")
    assert key.startswith(f"exports/{user['_id']}/")
    saved = stored_file(key)
    assert saved["CacheControl"] == storage.NO_CACHE
    exported = json.loads(saved["Body"].read())
    assert exported["profile"]["email"] == "nilay@example.com"
    assert "password_hash" not in json.dumps(exported)
    assert len(exported["sessions"]) == 1


async def test_export_needs_login(client: AsyncClient) -> None:
    assert (await client.post(f"{ME}/export")).status_code == 401


async def test_export_is_limited_to_3_per_hour(client: AsyncClient) -> None:
    headers = await signed_in(client)
    for _ in range(3):
        assert (await client.post(f"{ME}/export", headers=headers)).status_code == 200

    res = await client.post(f"{ME}/export", headers=headers)
    assert res.status_code == 429
