import socket

import httpx
import pytest

from app.errors import AppError
from app.llm.net import PinnedTransport, check_base_url


def resolver(*addresses: str):
    def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


@pytest.mark.parametrize(
    ("url", "addresses", "allow_local"),
    [
        ("https://api.example.com/v1", ["93.184.216.34"], False),
        ("http://localhost:11434/v1", ["127.0.0.1"], True),
        ("http://192.168.1.20:8080/v1", ["192.168.1.20"], True),
    ],
)
def test_allowed_urls(url: str, addresses: list[str], allow_local: bool) -> None:
    target = check_base_url(url, allow_local=allow_local, resolve=resolver(*addresses))
    assert target.addresses == addresses


@pytest.mark.parametrize(
    ("url", "addresses", "allow_local"),
    [
        ("http://api.example.com/v1", ["93.184.216.34"], False),  # plain http to the internet
        ("https://localhost/v1", ["127.0.0.1"], False),
        ("https://internal.example.com", ["10.0.0.5"], False),
        ("https://evil.example.com", ["93.184.216.34", "127.0.0.1"], False),  # any bad address
        ("https://metadata.example", ["169.254.169.254"], True),  # never, even locally
        ("https://v6.example", ["fe80::1"], True),
        ("https://zero.example", ["0.0.0.0"], True),
        ("https://user:pass@api.example.com", ["93.184.216.34"], False),
        ("ftp://api.example.com", ["93.184.216.34"], False),
        ("https://api.example.com/v1?x=1", ["93.184.216.34"], False),
        ("not a url", [], False),
    ],
)
def test_rejected_urls(url: str, addresses: list[str], allow_local: bool) -> None:
    with pytest.raises(AppError) as error:
        check_base_url(url, allow_local=allow_local, resolve=resolver(*addresses))
    assert error.value.code == "invalid_base_url"
    assert error.value.status == 422


def test_unresolvable_host() -> None:
    def fail(host: str, port: int) -> list[str]:
        raise socket.gaierror("nope")

    with pytest.raises(AppError) as error:
        check_base_url("https://nowhere.example", allow_local=False, resolve=fail)
    assert error.value.code == "invalid_base_url"


async def test_pinned_transport_connects_to_the_checked_address() -> None:
    seen: list[httpx.Request] = []

    class Recorder(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"ok": True})

    target = check_base_url(
        "https://api.example.com/v1", allow_local=False, resolve=resolver("93.184.216.34")
    )
    transport = PinnedTransport(target, inner=Recorder())
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get("https://api.example.com/v1/models")
        with pytest.raises(AppError):
            await client.get("https://other.example.com/v1/models")
    assert str(seen[0].url) == "https://93.184.216.34/v1/models"
    assert seen[0].headers["host"] == "api.example.com"
    assert seen[0].extensions["sni_hostname"] == "api.example.com"
    assert len(seen) == 1
