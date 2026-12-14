import os

os.environ["MONGO_NAME"] = "qwizo_test"
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["AWS_REGION"] = "ap-southeast-2"
os.environ["S3_BUCKET"] = "qwizo-test-bucket"

from collections.abc import AsyncGenerator, Generator

import pytest
from httpx import ASGITransport, AsyncClient
from moto import mock_aws

from app.core.config import get_settings
from app.core.db import get_db
from app.integrations import mailer, storage
from main import api, lifespan

get_settings().smtp_password = None


@pytest.fixture(scope="session", autouse=True)
def fake_s3() -> Generator[None]:
    with mock_aws():
        settings = get_settings()
        storage.s3_client().create_bucket(
            Bucket=settings.s3_bucket,
            CreateBucketConfiguration={"LocationConstraint": settings.aws_region},
        )
        yield


@pytest.fixture(scope="session", autouse=True)
async def mongo() -> AsyncGenerator[None]:
    async with lifespan(api):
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
    transport = ASGITransport(app=api)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
