import os

os.environ["MONGO_NAME"] = "qwizo_test"

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.db import get_db
from app.integrations import mailer
from main import app, lifespan

get_settings().smtp_password = None


@pytest.fixture(scope="session", autouse=True)
async def mongo() -> AsyncGenerator[None]:
    async with lifespan(app):
        yield


@pytest.fixture(autouse=True)
async def clean_db(mongo: None) -> None:
    assert get_settings().mongo_name.endswith("_test")
    mailer.outbox.clear()
    db = get_db()
    for name in await db.list_collection_names():
        await db[name].delete_many({})


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
