from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


async def test_security_headers(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


async def test_large_bodies_are_refused(client: AsyncClient) -> None:
    body = '{"url": "' + "a" * 70_000 + '"}'
    response = await client.post(
        "/api/repositories/analyze", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "body_too_large"


async def test_large_streamed_bodies_are_refused(client: AsyncClient) -> None:
    async def chunks():
        for _ in range(100):
            yield b"x" * 1000

    response = await client.post(
        "/api/repositories/analyze", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413


async def test_rate_limit_on_expensive_endpoints(settings: Settings) -> None:
    settings.rate_limit_per_minute = 3
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        codes = [
            (await client.post("/api/providers/validate", json={})).status_code for _ in range(5)
        ]
    assert codes[:3] == [400, 400, 400]  # no provider configured, but counted
    assert codes[3:] == [429, 429]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        limited = await client.post("/api/providers/validate", json={})
        assert int(limited.headers["retry-after"]) > 0
        assert limited.json()["error"]["code"] == "rate_limited"
        assert (await client.get("/api/health")).status_code == 200  # reads are not limited


FRONTEND = {"Origin": "http://localhost:3000"}


async def test_rate_limited_responses_reach_the_frontend(settings: Settings) -> None:
    # Without CORS headers the browser hides the 429 and the page says the backend is down.
    settings.rate_limit_per_minute = 1
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        await client.post("/api/providers/validate", json={}, headers=FRONTEND)
        limited = await client.post("/api/providers/validate", json={}, headers=FRONTEND)
    assert limited.status_code == 429
    assert limited.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert limited.json()["error"]["code"] == "rate_limited"


async def test_too_large_responses_reach_the_frontend(client: AsyncClient) -> None:
    body = '{"url": "' + "a" * 70_000 + '"}'
    response = await client.post(
        "/api/repositories/analyze",
        content=body,
        headers={"Content-Type": "application/json", **FRONTEND},
    )
    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


async def test_unexpected_errors_keep_the_error_shape_and_reach_the_frontend(
    app: FastAPI, client: AsyncClient
) -> None:
    async def broken() -> None:
        raise RuntimeError("boom")

    app.add_api_route("/api/broken", broken)
    response = await client.get("/api/broken", headers=FRONTEND)
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json() == {
        "error": {"code": "internal_error", "message": "Something went wrong on the server."}
    }
