from fastapi import FastAPI
from httpx import AsyncClient

FRONTENDS = ["http://localhost:3000", "http://127.0.0.1:3000"]


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


async def test_unknown_route_uses_error_schema(client: AsyncClient) -> None:
    response = await client.get("/api/nothing")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not Found"}}


async def test_unexpected_error_hides_details(app: FastAPI, client: AsyncClient) -> None:
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    response = await client.get("/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret detail" not in response.text


async def test_frontend_origin_gets_cors_header(client: AsyncClient) -> None:
    for origin in FRONTENDS:
        response = await client.get("/api/health", headers={"Origin": origin})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


async def test_other_website_is_rejected(client: AsyncClient) -> None:
    for origin in ("https://evil.example", "null", "http://localhost:3000.evil.example"):
        response = await client.get("/api/health", headers={"Origin": origin})
        assert response.status_code == 403, origin
        assert "access-control-allow-origin" not in response.headers


async def test_rebound_host_is_rejected(client: AsyncClient) -> None:
    response = await client.get("/api/health", headers={"Host": "evil.example:8000"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_host"


async def test_non_json_body_is_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/health", content="{}", headers={"Content-Type": "text/plain"}
    )
    assert response.status_code == 415


async def test_outdated_schema_is_rebuilt(tmp_path) -> None:
    import sqlite3

    from sqlalchemy import text

    from app.services.database import SCHEMA_VERSION, create_engine, prepare_database

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT)")
        connection.execute("INSERT INTO files (path) VALUES ('a.py')")
        connection.execute("PRAGMA user_version = 1")
    engine = create_engine(f"sqlite+aiosqlite:///{path}")
    assert await prepare_database(engine) is True
    async with engine.connect() as connection:
        columns = {row[1] for row in await connection.execute(text("PRAGMA table_info(files)"))}
        version = (await connection.execute(text("PRAGMA user_version"))).scalar()
    assert {"symbol_count", "parse_error"} <= columns
    assert version == SCHEMA_VERSION
    assert await prepare_database(engine) is False
    await engine.dispose()
