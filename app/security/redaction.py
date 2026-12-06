from urllib.parse import urlsplit


def redact_url(url: str) -> str:
    """Return a log-safe representation: scheme://host/...

    Strips path, query string, fragment, and credentials so PII in
    query parameters never reaches logs.
    """
    try:
        p = urlsplit(url)
        host = p.hostname or "?"
        return f"{p.scheme}://{host}/..."
    except Exception:
        return "<invalid-url>"