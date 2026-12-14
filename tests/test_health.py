from httpx import AsyncClient


async def test_health(client: AsyncClient) -> None:
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert "X-Request-ID" in res.headers


async def test_ready(client: AsyncClient) -> None:
    res = await client.get("/ready")
    assert res.status_code == 200
    assert res.json()["data"] == {"mongo": "ok"}


async def test_unknown_route_uses_error_shape(client: AsyncClient) -> None:
    res = await client.get("/nope")
    assert res.status_code == 404
    assert res.json() == {
        "success": False,
        "message": "Not Found",
        "code": "NOT_FOUND",
        "details": {},
    }


async def test_cors_allows_frontend(client: AsyncClient) -> None:
    res = await client.options(
        "/api/v1/auth/register",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"
