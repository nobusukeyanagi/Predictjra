"""Small shared HTTP transport. Callers own source validation and retry policy."""
import json
from urllib.request import Request, urlopen

BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0"}
PUBLICATION_HEADERS = {"Cache-Control": "no-cache", "User-Agent": "Predictjra-Actions"}


def fetch_bytes(url, *, timeout, limit, headers=None, opener=None):
    """Return bounded response bytes and declared charset without guessing."""
    open_url = urlopen if opener is None else opener
    with open_url(Request(url, headers=BROWSER_HEADERS if headers is None else headers),
                  timeout=timeout) as response:
        raw = response.read(limit)
        charset = response.headers.get_content_charset()
    return raw, charset


def fetch_html(url, *, timeout, limit, default_charset="utf-8", opener=None):
    raw, charset = fetch_bytes(url, timeout=timeout, limit=limit, opener=opener)
    return raw.decode(charset or default_charset, errors="replace")


def fetch_public_json(url, *, timeout, opener=None):
    """Use the existing publication comparison headers; propagate all failures."""
    open_url = urlopen if opener is None else opener
    with open_url(Request(url, headers=PUBLICATION_HEADERS), timeout=timeout) as response:
        return json.load(response)
