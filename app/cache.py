"""Redis cache. If Redis is down the app still works, only slower."""
import hashlib
import json
import logging

import redis

from .config import REDIS_URL, cfg

log = logging.getLogger("cache")
r = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1, socket_timeout=3)


def key(kind: str, *parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return f"{kind}:{hashlib.sha256(raw.encode()).hexdigest()[:32]}"


def get(k: str) -> bytes | None:
    try:
        value = r.get(k)
        r.incr("stats:hit" if value is not None else "stats:miss")
        return value
    except redis.RedisError as e:
        log.warning("Redis unavailable: %s", e)
        return None


def put(k: str, value: bytes | str, kind: str) -> None:
    try:
        r.set(k, value, ex=int(cfg()["cache_days"][kind] * 86400))
    except redis.RedisError as e:
        log.warning("Redis unavailable: %s", e)


def cached_json(kind: str, parts: tuple, load):
    """Return the cached JSON value, or call load() and cache what it returns."""
    k = key(kind, *parts)
    hit = get(k)
    if hit is not None:
        return json.loads(hit)
    value = load()
    put(k, json.dumps(value, ensure_ascii=False), kind)
    return value


def stats() -> dict:
    try:
        return {"up": True, "hits": int(r.get("stats:hit") or 0), "misses": int(r.get("stats:miss") or 0)}
    except redis.RedisError:
        return {"up": False, "hits": 0, "misses": 0}
