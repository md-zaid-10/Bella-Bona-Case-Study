"""Checks companies against the global LEI register (GLEIF): official legal name, status and seat."""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .cache import cached_json
from .config import cfg
from .net import client
from .scoring import core_name

PER_MINUTE = 55  # GLEIF allows 60 requests a minute
_times: list[float] = []
_lock = threading.Lock()


def _slot() -> bool:
    with _lock:
        now = time.time()
        _times[:] = [t for t in _times if now - t < 60]
        if len(_times) >= PER_MINUTE:
            return False
        _times.append(now)
        return True


class _Busy(Exception):
    pass


def lookup(name: str, city: str) -> dict | None:
    """The register entry, only if the names really match. None = not found or not checked."""
    name = re.sub(r"\s+", " ", name.replace(",", " "))

    def load():
        if not _slot():
            raise _Busy
        with client(8) as c:
            resp = c.get(cfg()["sources"]["gleif"], params={
                "page[size]": 5, "filter[entity.legalAddress.country]": "DE", "filter[entity.names]": name})
            resp.raise_for_status()
            return [{"lei": r["id"], "name": e["legalName"]["name"], "status": e["status"],
                     "city": e["legalAddress"].get("city", ""), "postcode": e["legalAddress"].get("postalCode", "")}
                    for r in resp.json()["data"] for e in [r["attributes"]["entity"]]]
    try:
        rows = cached_json("register", (name,), load)
    except (_Busy, httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
    wanted = core_name(name, city)
    same = [r for r in rows if core_name(r["name"], city) == wanted]
    # Several legal entities can share a name: prefer one that is active.
    return min(same, key=lambda r: r["status"] != "ACTIVE", default=None)


def verify(companies: list[dict], city: str) -> int:
    with ThreadPoolExecutor(5) as ex:
        found = list(ex.map(lambda c: lookup(c.get("legal_name") or c["name"], city), companies))
    for co, entry in zip(companies, found):
        co["register"] = entry
    return sum(f is not None for f in found)
