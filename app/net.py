"""All outgoing HTTP goes through here."""
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from .config import USER_AGENT

TRANSPORT: httpx.BaseTransport | None = None  # replaced by the tests
MAX_BYTES = 1_500_000


def client(timeout: float = 20) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=TRANSPORT,
                        headers={"User-Agent": USER_AGENT, "Accept-Language": "de,en;q=0.7"})


def is_public(url: str) -> bool:
    """Website addresses come from public databases that anyone can edit,
    so never let them point at this computer or the local network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if TRANSPORT is not None:
        return True
    try:
        infos = socket.getaddrinfo(parts.hostname, None)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


def fetch_page(c: httpx.Client, url: str) -> tuple[str, str] | None:
    """Fetch one HTML page, checking every redirect. Returns (final_url, html)."""
    for _ in range(5):
        if not is_public(url):
            return None
        with c.stream("GET", url, follow_redirects=False) as resp:
            if resp.is_redirect:
                url = urljoin(url, resp.headers.get("location", ""))
                continue
            if resp.status_code != 200 or "html" not in resp.headers.get("content-type", "html"):
                return None
            body = b""
            for chunk in resp.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            return url, body.decode(resp.encoding or "utf-8", errors="replace")
    return None
