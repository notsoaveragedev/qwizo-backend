from app.integrations import storage


def test_public_url_and_key_from_url_match() -> None:
    url = storage.public_url("avatars/a.webp")
    assert url == "https://qwizo-test-bucket.s3.ap-southeast-2.amazonaws.com/avatars/a.webp"
    assert storage.key_from_url(url) == "avatars/a.webp"


def test_key_from_url_ignores_other_hosts() -> None:
    assert storage.key_from_url("http://localhost:8001/uploads/avatars/a.webp") is None


async def test_deleting_a_foreign_url_does_nothing() -> None:
    await storage.delete_public_file("https://example.com/avatars/a.webp")
