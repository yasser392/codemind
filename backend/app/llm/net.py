"""Safe connections to user-supplied provider URLs (SSRF protection).

The host is resolved once, every address is checked, and the connection then goes to a
checked address, so DNS cannot be switched to an internal address between check and use.
"""

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.errors import AppError

Resolver = Callable[[str, int], list[str]]


def system_resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


@dataclass(frozen=True)
class CheckedTarget:
    url: str
    scheme: str
    host: str
    port: int
    addresses: list[str]


def _invalid(message: str) -> AppError:
    return AppError("invalid_base_url", message, 422)


def _allowed(address: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_local: bool) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    # Link-local covers cloud metadata services (169.254.169.254); never allowed.
    if (
        address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
    ):
        return False
    if address.is_loopback or address.is_private:
        return allow_local
    return address.is_global


def check_base_url(
    url: str, *, allow_local: bool, resolve: Resolver = system_resolve
) -> CheckedTarget:
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError as error:
        raise _invalid("The base URL is not valid.") from error
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise _invalid("The base URL must start with https://.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise _invalid("The base URL must not contain credentials, a query or a fragment.")
    host = parts.hostname.lower()
    port = port or (443 if parts.scheme == "https" else 80)
    try:
        addresses = resolve(host, port)
    except (OSError, UnicodeError) as error:
        raise _invalid(f"The host {host} could not be resolved.") from error
    if not addresses:
        raise _invalid(f"The host {host} could not be resolved.")
    parsed = [ipaddress.ip_address(a.split("%")[0]) for a in addresses]
    if not all(_allowed(address, allow_local) for address in parsed):
        hint = "" if allow_local else " Set ALLOW_LOCAL_PROVIDERS=true for a local model server."
        raise _invalid(f"The base URL points to a private or reserved address.{hint}")
    is_local = all(address.is_loopback or address.is_private for address in parsed)
    if parts.scheme == "http" and not is_local:
        raise _invalid("The base URL must use https:// unless it is on your own network.")
    clean = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")
    return CheckedTarget(clean, parts.scheme, host, port, addresses)


class PinnedTransport(httpx.AsyncBaseTransport):
    """Sends requests for the checked host to its checked address, with the original Host
    header and TLS server name, and refuses every other host."""

    def __init__(
        self, target: CheckedTarget, inner: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.target = target
        self.inner = inner or httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if (
            url.host.lower() != self.target.host
            or (url.port or self.target.port) != self.target.port
        ):
            raise _invalid("The provider tried to send the request to another host.")
        request.url = url.copy_with(host=self.target.addresses[0])
        request.headers["Host"] = url.netloc.decode("ascii")
        request.extensions = {**request.extensions, "sni_hostname": self.target.host}
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()
