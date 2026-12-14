import base64
import json
from typing import get_args

from httpx import AsyncClient

from app.core.collections import COL
from app.core.db import get_db
from app.integrations import storage
from app.schemas.media import ImageType
from app.services.media import EXTENSIONS
from tests.helpers import signed_in

URL = "/api/v1/media/upload-url"


def upload_policy(fields: dict[str, str]) -> dict:
    return json.loads(base64.b64decode(fields["policy"]))


async def test_upload_url_is_a_signed_form_for_the_users_folder(client: AsyncClient) -> None:
    headers = await signed_in(client)
    user = await get_db()[COL.users].find_one({"username": "nilay"})
    assert user is not None

    res = await client.post(URL, json={"content_type": "image/png"}, headers=headers)
    assert res.status_code == 200
    data = res.json()["data"]

    key = data["fields"]["key"]
    assert key.startswith(f"media/{user['_id']}/")
    assert key.endswith(".png")
    assert data["file_url"] == storage.public_url(key)
    assert data["fields"]["Content-Type"] == "image/png"
    assert "x-amz-signature" in data["fields"]
    assert data["expires_in"] == 300


async def test_upload_policy_limits_type_and_size(client: AsyncClient) -> None:
    headers = await signed_in(client)
    res = await client.post(URL, json={"content_type": "image/jpeg"}, headers=headers)
    conditions = upload_policy(res.json()["data"]["fields"])["conditions"]

    assert {"Content-Type": "image/jpeg"} in conditions
    assert ["content-length-range", 1, 5 * 1024 * 1024] in conditions


async def test_every_upload_gets_a_new_key(client: AsyncClient) -> None:
    headers = await signed_in(client)
    body = {"content_type": "image/webp"}

    first = (await client.post(URL, json=body, headers=headers)).json()["data"]
    second = (await client.post(URL, json=body, headers=headers)).json()["data"]
    assert first["fields"]["key"] != second["fields"]["key"]


async def test_only_images_are_allowed(client: AsyncClient) -> None:
    headers = await signed_in(client)
    res = await client.post(URL, json={"content_type": "text/html"}, headers=headers)
    assert res.status_code == 422


async def test_upload_url_needs_login(client: AsyncClient) -> None:
    res = await client.post(URL, json={"content_type": "image/png"})
    assert res.status_code == 401


def test_every_allowed_type_has_an_extension() -> None:
    assert set(EXTENSIONS) == set(get_args(ImageType))


async def test_upload_url_is_limited_to_50_per_hour(client: AsyncClient) -> None:
    headers = await signed_in(client)
    body = {"content_type": "image/png"}
    for _ in range(50):
        assert (await client.post(URL, json=body, headers=headers)).status_code == 200

    res = await client.post(URL, json=body, headers=headers)
    assert res.status_code == 429
