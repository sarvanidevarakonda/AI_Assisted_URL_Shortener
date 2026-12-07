import ipaddress
import re
from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, field_validator

MAX_URL_LEN = 2048
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


class URLRequest(BaseModel):
    """Request payload for creating a shortened URL."""

    original_url: str

    @field_validator("original_url")
    @classmethod
    def validate_original_url(cls, value: str) -> str:
        """Ensure the URL is structurally valid, safe, and uses HTTP/HTTPS."""
        if not isinstance(value, str) or not value.strip():
            raise ValueError("original_url must be a non-empty string")

        value = value.strip()

        if len(value) > MAX_URL_LEN:
            raise ValueError("URL is too long")
        if CTRL_RE.search(value):
            raise ValueError("URL contains control characters")
        if any(ch.isspace() for ch in value):
            raise ValueError("URL must not contain whitespace")
        if value.startswith("//"):
            raise ValueError("URL must include a scheme (http/https)")

        try:
            parsed = urlsplit(value)
        except ValueError as exc:
            raise ValueError(f"Invalid URL: {exc}") from exc

        if parsed.scheme not in ("http", "https"):
            raise ValueError("URL must use http or https scheme")
        if not parsed.hostname:
            raise ValueError("URL must include a host")
        if parsed.username or parsed.password or "@" in parsed.netloc:
            raise ValueError("URL must not contain userinfo (@)")

        try:
            if parsed.port is not None and not (1 <= parsed.port <= 65535):
                raise ValueError("Invalid port")
        except ValueError:
            raise ValueError("Invalid port")

        host = parsed.hostname.lower()
        
        # Localhost passes Pydantic here to give a clean 400 from the URL validator
        # downstream (which enforces the stricter policy). Do not add IP checks here —
        # url_validator.validate_url() owns the security policy.
        if host == "localhost":
            return value
            
        # Must contain a dot (e.g. example.com)
        if "." not in host:
            raise ValueError("original_url host must be a domain name or localhost")

        try:
            ip = ipaddress.ip_address(host)
            if any([ip.is_private, ip.is_loopback, ip.is_link_local, ip.is_reserved, ip.is_multicast, ip.is_unspecified]):
                raise ValueError("Destination IP is not allowed (private/internal)")
        except ValueError:
            # Not an IP address, check if it's a blocked internal hostname
            if host.endswith((".local", ".internal", ".localhost")):
                raise ValueError("Destination hostname is not allowed (internal)")

        return value


class URLResponse(BaseModel):
    """Response containing a shortened URL and its original URL."""
    model_config = ConfigDict(from_attributes=True)
    short_code: str
    short_url: str
    original_url: str


class AnalyticsResponse(BaseModel):
    """Response containing URL metadata and click analytics."""
    model_config = ConfigDict(from_attributes=True)
    original_url: str
    short_code: str
    click_count: int
    created_at: datetime