"""Endpoints a user types must be public https: Nova must not be pointed at internal machines."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeEndpoint(ValueError):
    pass


def check_public_https(url: str, *, resolve=None) -> str:
    """The URL without its trailing slash, if it is https and every address it resolves to is public."""
    parts = urlsplit((url or "").strip())
    if parts.scheme != "https" or not parts.hostname:
        raise UnsafeEndpoint("Use an https:// address.")
    if parts.username or parts.password:
        raise UnsafeEndpoint("The address must not contain a user name or password.")
    try:
        found = (resolve or socket.getaddrinfo)(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError):
        raise UnsafeEndpoint(f"The host {parts.hostname} could not be found.") from None
    for info in found:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global or address.is_multicast:
            raise UnsafeEndpoint(f"{parts.hostname} is an internal address; only public endpoints are allowed.")
    if not found:
        raise UnsafeEndpoint(f"The host {parts.hostname} could not be found.")
    return parts.geturl().rstrip("/")
