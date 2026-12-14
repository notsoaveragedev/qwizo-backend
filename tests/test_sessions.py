from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from tests.helpers import PASSWORD, auth_header, login, refresh_cookie, register

REFRESH = "/api/v1/auth/refresh"
SESSIONS = "/api/v1/auth/sessions"


async def logged_in(client: AsyncClient) -> tuple[str, str]:
    await register(client)
    data = await login(client)
    return data["access_token"], client.cookies["refresh_token"]


async def test_login_sets_httponly_refresh_cookie(client: AsyncClient) -> None:
    await register(client)
    res = await client.post(
        "/api/v1/auth/login", json={"email": "nilay@example.com", "password": PASSWORD}
    )
    cookie = res.headers["set-cookie"]
    assert "refresh_token=" in cookie
    assert "HttpOnly" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert "samesite=lax" in cookie.lower()


async def test_refresh_gives_new_access_token_and_rotates_cookie(client: AsyncClient) -> None:
    _, old_refresh = await logged_in(client)

    res = await client.post(REFRESH)
    assert res.status_code == 200
    assert res.json()["data"]["access_token"]
    assert client.cookies["refresh_token"] != old_refresh


async def test_reusing_an_old_refresh_token_kills_the_session(client: AsyncClient) -> None:
    _, old_refresh = await logged_in(client)
    await client.post(REFRESH)
    new_refresh = client.cookies["refresh_token"]
    client.cookies.clear()
    minute_ago = datetime.now(UTC) - timedelta(minutes=1)
    await get_db()[COL.sessions].update_many({}, {"$set": {"rotated_at": minute_ago}})

    stolen = await client.post(REFRESH, headers=refresh_cookie(old_refresh))
    assert stolen.status_code == 401

    real = await client.post(REFRESH, headers=refresh_cookie(new_refresh))
    assert real.status_code == 401


async def test_same_token_twice_within_grace_is_not_treated_as_theft(client: AsyncClient) -> None:
    _, old_refresh = await logged_in(client)
    await client.post(REFRESH)
    new_refresh = client.cookies["refresh_token"]
    client.cookies.clear()

    slow_tab = await client.post(REFRESH, headers=refresh_cookie(old_refresh))
    assert slow_tab.status_code == 401
    still_ok = await client.post(REFRESH, headers=refresh_cookie(new_refresh))
    assert still_ok.status_code == 200


async def test_refresh_without_cookie_is_401(client: AsyncClient) -> None:
    res = await client.post(REFRESH)
    assert res.status_code == 401


async def test_logout_revokes_the_refresh_token(client: AsyncClient) -> None:
    _, refresh_token = await logged_in(client)

    res = await client.post("/api/v1/auth/logout")
    assert res.status_code == 200

    client.cookies.clear()
    again = await client.post(REFRESH, headers=refresh_cookie(refresh_token))
    assert again.status_code == 401


async def test_access_token_stops_working_right_after_logout(client: AsyncClient) -> None:
    access, _ = await logged_in(client)
    await client.post("/api/v1/auth/logout")

    res = await client.get("/api/v1/auth/me", headers=auth_header(access))
    assert res.status_code == 401


async def test_list_and_revoke_sessions(client: AsyncClient) -> None:
    await register(client)
    first = await login(client)
    await login(client)
    headers = auth_header(first["access_token"])

    sessions = (await client.get(SESSIONS, headers=headers)).json()["data"]
    assert len(sessions) == 2
    assert [s["is_current"] for s in sessions].count(True) == 1

    other = next(s for s in sessions if not s["is_current"])
    res = await client.delete(f"{SESSIONS}/{other['id']}", headers=headers)
    assert res.status_code == 200
    assert len((await client.get(SESSIONS, headers=headers)).json()["data"]) == 1


async def test_revoke_session_with_bad_id_is_404(client: AsyncClient) -> None:
    access, _ = await logged_in(client)

    res = await client.delete(f"{SESSIONS}/not-an-id", headers=auth_header(access))
    assert res.status_code == 404


async def test_cannot_revoke_someone_elses_session(client: AsyncClient) -> None:
    await register(client, "alice")
    alice = await login(client, "alice")
    await register(client, "bob")
    bob = await login(client, "bob")
    bob_sessions = (await client.get(SESSIONS, headers=auth_header(bob["access_token"]))).json()

    res = await client.delete(
        f"{SESSIONS}/{bob_sessions['data'][0]['id']}", headers=auth_header(alice["access_token"])
    )
    assert res.status_code == 404


async def test_revoke_others_keeps_this_session(client: AsyncClient) -> None:
    await register(client)
    first = await login(client)
    second = await login(client)

    res = await client.post(f"{SESSIONS}/revoke-others", headers=auth_header(first["access_token"]))
    assert res.status_code == 200
    me = "/api/v1/auth/me"
    assert (await client.get(me, headers=auth_header(first["access_token"]))).status_code == 200
    assert (await client.get(me, headers=auth_header(second["access_token"]))).status_code == 401


async def test_logout_all(client: AsyncClient) -> None:
    access, _ = await logged_in(client)
    await login(client)

    await client.post("/api/v1/auth/logout-all", headers=auth_header(access))
    assert (await client.get(SESSIONS, headers=auth_header(access))).status_code == 401
    assert (await client.post(REFRESH)).status_code == 401
