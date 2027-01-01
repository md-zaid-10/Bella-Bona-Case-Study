"""One shared password in front of everything, for a copy of the app that is online. Off when APP_PASSWORD is empty."""
import base64
import binascii
import hashlib
import hmac
import os
from http.cookies import CookieError, SimpleCookie

COOKIE = "lead_engine"
OPEN = "/healthz"  # the host asks here whether the app is up


def _token(password: str) -> str:
    return hmac.new(password.encode(), b"lead-engine-session", hashlib.sha256).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _typed(header: str) -> str:
    """The password from a Basic login. Any user name is accepted."""
    kind, _, value = header.partition(" ")
    if kind.lower() != "basic":
        return ""
    try:
        return base64.b64decode(value, validate=True).decode().partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        return ""


def _cookie(header: str) -> str:
    try:
        found = SimpleCookie(header).get(COOKIE)
    except CookieError:
        return ""
    return found.value if found else ""


class Gate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        password = os.getenv("APP_PASSWORD", "")
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        if scope["type"] == "http" and scope["path"] == OPEN:
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            return await send({"type": "http.response.body", "body": b"ok"})
        if not password:
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        token = _token(password)
        if _same(_cookie(headers.get("cookie", "")), token):
            return await self.app(scope, receive, send)
        if _same(_typed(headers.get("authorization", "")), password):
            # The cookie also lets the voice call in: not every browser repeats a Basic login for a WebSocket.
            secure = "; Secure" if headers.get("x-forwarded-proto", scope["scheme"]).startswith("https") else ""
            cookie = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800{secure}".encode()

            async def with_cookie(message):
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []), (b"set-cookie", cookie)]}
                await send(message)
            return await self.app(scope, receive, with_cookie if scope["type"] == "http" else send)

        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        await send({"type": "http.response.start", "status": 401, "headers": [
            (b"content-type", b"text/plain; charset=utf-8"), (b"www-authenticate", b'Basic realm="Lead engine", charset="UTF-8"')]})
        await send({"type": "http.response.body", "body": b"Password needed."})
