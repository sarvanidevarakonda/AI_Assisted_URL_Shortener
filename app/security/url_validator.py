"""URL validation for the shortener API.

Rejects: non-http(s) schemes, missing host, userinfo, control chars /
internal whitespace, over-long URLs, private/loopback/link-local IPs,
cloud metadata endpoints. Localhost is allowed only when
ALLOW_LOCALHOST_URLS=true (useful for local demos, not for production).
"""

import ipaddress
import os
import re
from urllib.parse import urlparse

MAX_URL_LENGTH = int(os.getenv("MAX_URL_LENGTH", "2048"))
ALLOW_LOCALHOST = os.getenv("ALLOW_LOCALHOST_URLS", "false").lower() in ("1", "true", "yes")

LOCALHOST_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}

METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
    "fd00:ec2::254",
}

_CTRL_OR_WS = re.compile(r"[\x00-\x1f\x7f\s]")


class URLValidationError(ValueError):
    """Raised with a safe, non-sensitive message."""


def validate_url(raw: str) -> str:
    if not isinstance(raw, str):
        raise URLValidationError("URL must be a string")

    candidate = raw.strip()
    if not candidate:
        raise URLValidationError("URL is required")
    if len(candidate) > MAX_URL_LENGTH:
        raise URLValidationError(f"URL exceeds {MAX_URL_LENGTH} characters")
    if _CTRL_OR_WS.search(candidate):
        raise URLValidationError("URL contains control characters or whitespace")

    try:
        parsed = urlparse(candidate)
    except ValueError as exc:
        raise URLValidationError("URL is malformed") from exc

    if parsed.scheme not in ("http", "https"):
        raise URLValidationError("Only http and https URLs are supported")
    if not parsed.netloc:
        raise URLValidationError("URL has no host")
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        raise URLValidationError("URLs must not contain userinfo (user:pass@host)")

    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise URLValidationError("URL has no host")
    if host in METADATA_HOSTS:
        raise URLValidationError("URL targets a cloud metadata endpoint")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        blocked = (
            ip.is_loopback or ip.is_private or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified
        )
        if not ALLOW_LOCALHOST and blocked:
            raise URLValidationError("URL targets a private, loopback, or reserved address")
    else:
        if host in LOCALHOST_NAMES and not ALLOW_LOCALHOST:
            raise URLValidationError("URL targets localhost")
        elif "." not in host and host not in LOCALHOST_NAMES:
            raise URLValidationError("URL host must contain a dot")

    return candidate