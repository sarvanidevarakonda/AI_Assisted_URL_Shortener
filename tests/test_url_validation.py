import os
import pytest
from app.security.url_validator import validate_url, URLValidationError


@pytest.fixture(autouse=True)
def _strict_mode(monkeypatch):
    """Force localhost rejection for this module, regardless of env."""
    import app.security.url_validator as v
    monkeypatch.setattr(v, "ALLOW_LOCALHOST", False)


@pytest.mark.parametrize("url", [
    "https://example.com",
    "https://example.com/path?q=1#frag",
    "http://sub.example.co.uk:8080/x",
    "  https://example.com  ",   # trimmed
])
def test_accepts_valid_urls(url):
    assert validate_url(url) == url.strip()


@pytest.mark.parametrize("url", [
    "", "   ",
    "example.com",                          # no scheme
    "ftp://example.com",                    # bad scheme
    "javascript:alert(1)",
    "file:///etc/passwd",
    "http://",                              # no host
    "http://user:pass@example.com",         # userinfo
    "http://user@example.com",
    "http://exa mple.com",                  # whitespace
    "http://exam\x00ple.com",               # NUL
    "http://exam\x1bple.com",               # ESC
    "http://127.0.0.1",                     # loopback IP
    "http://10.1.2.3",                      # RFC1918
    "http://192.168.1.1",
    "http://172.16.0.1",
    "http://169.254.169.254",               # IMDS
    "http://[::1]",                         # IPv6 loopback
    "http://[fc00::1]",                     # IPv6 ULA
    "http://[fe80::1]",
    "http://metadata.google.internal",
    "http://localhost",                     # strict mode
    "http://nodot",
])
def test_rejects_unsafe_urls(url):
    with pytest.raises(URLValidationError):
        validate_url(url)


def test_rejects_overlong_url():
    with pytest.raises(URLValidationError):
        validate_url("https://example.com/" + "a" * 3000)