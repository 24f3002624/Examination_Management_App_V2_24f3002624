import hashlib
import json
import os
import time

from flask import jsonify, make_response
import redis

from config import Config
from database import resolve_database_path

CACHE_TTL_EXAMS = int(os.environ.get("CACHE_TTL_EXAMS", "180"))
CACHE_TTL_SLOTS = int(os.environ.get("CACHE_TTL_SLOTS", "60"))
CACHE_TTL_RUBRICS = int(os.environ.get("CACHE_TTL_RUBRICS", "300"))

_redis_client = None
_memory_revoked_tokens = {}


def _is_cache_enabled():
    default_flag = "1" if Config.CACHE_ENABLED else "0"
    return os.environ.get("CACHE_ENABLED", default_flag) == "1"


def _redis_url():
    return os.environ.get("REDIS_URL", Config.REDIS_URL)


def _db_namespace():
    # Prefix keys by DB path hash so test and live databases never share cache entries
    db_path = os.path.abspath(resolve_database_path())
    return hashlib.sha1(db_path.encode("utf-8")).hexdigest()[:10]


def make_cache_key(category, *parts):
    if not parts:
        suffix = "all"
    else:
        suffix = ":".join(str(p) for p in parts)
    return f"emp:{_db_namespace()}:{category}:{suffix}"


def get_redis_client():
    global _redis_client
    if not _is_cache_enabled():
        return None
    url = _redis_url()
    if not url or url.startswith("memory://"):
        return None

    if _redis_client is None:
        # protocol=2 keeps compatibility with older Windows Redis 3.x servers
        try:
            _redis_client = redis.Redis.from_url(url, protocol=2, decode_responses=True, socket_connect_timeout=1.5, socket_timeout=1.5)
        except TypeError:
            _redis_client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1.5, socket_timeout=1.5)

    try:
        _redis_client.ping()
        return _redis_client
    except Exception:
        return None


def get_cached_json(key):
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw is not None else None
    except Exception:
        return None


def set_cached_json(key, value, ttl=None):
    client = get_redis_client()
    if client is None:
        return False
    expiry = ttl if ttl is not None else Config.CACHE_DEFAULT_TTL
    try:
        client.set(key, json.dumps(value), ex=expiry)
        return True
    except Exception:
        return False


def cache_response(payload, cache_status, ttl):
    response = make_response(jsonify(payload), 200)
    response.headers["X-Cache"] = cache_status
    response.headers["X-Cache-TTL"] = str(ttl)
    return response


def invalidate_prefix(prefix):
    client = get_redis_client()
    if client is None:
        return 0
    try:
        keys = list(client.scan_iter(match=f"{prefix}*"))
        return client.delete(*keys) if keys else 0
    except Exception:
        return 0


def invalidate_exam_caches():
    namespace = _db_namespace()
    for category in ("exams", "slots", "rubrics", "student"):
        invalidate_prefix(f"emp:{namespace}:{category}:")


def revoke_token(jti, expires_in_seconds):
    if not jti:
        return
    ttl = max(int(expires_in_seconds), 1)
    client = get_redis_client()
    if client is not None:
        try:
            client.set(f"emp:revoked_jwt:{jti}", "1", ex=ttl)
            return
        except Exception:
            pass
    _memory_revoked_tokens[jti] = time.time() + ttl


def is_token_revoked(jti):
    if not jti:
        return False
    client = get_redis_client()
    if client is not None:
        try:
            return client.exists(f"emp:revoked_jwt:{jti}") == 1
        except Exception:
            pass

    expires_at = _memory_revoked_tokens.get(jti)
    if expires_at is None:
        return False
    if expires_at < time.time():
        _memory_revoked_tokens.pop(jti, None)
        return False
    return True


def get_cache_stats():
    client = get_redis_client()
    if client is None:
        return {"connected": False, "keys": 0, "emp_cached_keys": 0}
    try:
        info = client.info("stats")
        namespace = _db_namespace()
        app_keys = list(client.scan_iter(match=f"emp:{namespace}:*"))
        return {
            "connected": True,
            "keys": client.dbsize(),
            "emp_cached_keys": len(app_keys),
            "keyspace_hits": info.get("keyspace_hits", 0),
            "keyspace_misses": info.get("keyspace_misses", 0),
        }
    except Exception:
        return {"connected": False, "keys": 0, "emp_cached_keys": 0}
