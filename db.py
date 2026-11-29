"""Tiny key/value store: every setting of the bot lives here, so nothing is lost on a restart.

Backends (first one that is configured wins):
  1. MongoDB   - set MONGO_URL (or MONGODB_URI / MONGO_URI). MongoDB Atlas free tier works great on Heroku.
  2. Postgres  - set DATABASE_URL (or DB_URL).
  3. SQLite    - local file bot.db, only for your own computer. Heroku's disk is WIPED on every restart, so on
                 Heroku the bot refuses to start without a real database (ALLOW_TEMP_DB=1 overrides, quick tests only).

Public API (same for all backends): get, put, delete, items, scope_keys, count, kind.
"""
import json
import logging
import os
import time

_log = logging.getLogger("lisa.db")

_mongo_url = (os.environ.get("MONGO_URL") or os.environ.get("MONGODB_URI")
              or os.environ.get("MONGO_URI") or os.environ.get("MONGO_DB_URL") or "")
_sql_url = os.environ.get("DATABASE_URL") or os.environ.get("DB_URL") or ""

kind = ""        # "MongoDB" | "PostgreSQL" | "SQLite"
engine = None    # SQLAlchemy engine (only for Postgres / SQLite)

if _mongo_url:
    # ----------------------------------------------------------------------------------------- MongoDB
    try:
        from pymongo import MongoClient, ASCENDING
        from pymongo.errors import AutoReconnect, NetworkTimeout, ServerSelectionTimeoutError
    except ImportError:
        raise SystemExit("\n*** pymongo is not installed ***\nMONGO_URL is set but requirements.txt on this deploy has no pymongo.\n"
                         "Add the line  pymongo[srv]>=4.8,<5  to requirements.txt, push it, and redeploy.\n")

    kind = "MongoDB"
    _client = MongoClient(_mongo_url, serverSelectionTimeoutMS=15000, retryWrites=True, retryReads=True)
    try:
        _dbname = _client.get_default_database().name      # database named in the URL (.../mydb?...)
    except Exception:
        _dbname = os.environ.get("MONGO_DB_NAME", "lisa_bot")
    _col = _client[_dbname]["kv"]

    def _retry(fn):
        """Retry twice on a dropped connection / failover."""
        def wrapper(*a, **kw):
            for attempt in range(3):
                try:
                    return fn(*a, **kw)
                except (AutoReconnect, NetworkTimeout, ServerSelectionTimeoutError) as e:
                    if attempt == 2:
                        raise
                    _log.warning("MongoDB connection problem (%s), retrying", type(e).__name__)
                    time.sleep(0.5 * (attempt + 1))
        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper

    _retry(lambda: _col.create_index([("scope", ASCENDING), ("k", ASCENDING)], unique=True))()
    _log.info("Using MongoDB database '%s'", _dbname)

    @_retry
    def get(scope, k, default=None):
        r = _col.find_one({"scope": scope, "k": str(k)}, {"v": 1})
        return json.loads(r["v"]) if r else default

    @_retry
    def put(scope, k, value):
        _col.update_one({"scope": scope, "k": str(k)}, {"$set": {"v": json.dumps(value)}}, upsert=True)

    @_retry
    def delete(scope, k):
        return _col.delete_one({"scope": scope, "k": str(k)}).deleted_count > 0

    @_retry
    def items(scope):
        return {d["k"]: json.loads(d["v"]) for d in _col.find({"scope": scope}, {"k": 1, "v": 1})}

    @_retry
    def scope_keys(scope):
        return [d["k"] for d in _col.find({"scope": scope}, {"k": 1})]

    @_retry
    def count():
        """Total number of stored settings (shown in the startup log so you can see data survived the restart)."""
        return _col.count_documents({})

else:
    # ------------------------------------------------------------------------------ Postgres / SQLite
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError

    _url = _sql_url
    if not _url:
        if os.environ.get("DYNO") and os.environ.get("ALLOW_TEMP_DB") != "1":
            raise SystemExit(
                "\n*** NO DATABASE CONFIGURED ***\n"
                "On Heroku the disk is wiped on every restart, so all settings (welcome, filters, warns, federations...)\n"
                "would be lost. Add a database first, then restart:\n"
                "  heroku config:set MONGO_URL=mongodb+srv://user:pass@cluster.mongodb.net/lisa_bot   (MongoDB Atlas)\n"
                "or  heroku addons:create heroku-postgresql:essential-0\n"
                "or  heroku config:set DATABASE_URL=postgresql://user:pass@host/dbname\n"
                "(set ALLOW_TEMP_DB=1 to start anyway with a temporary database)\n")
        _url = "sqlite:///bot.db"
    if _url.startswith("postgres://"):
        _url = _url.replace("postgres://", "postgresql://", 1)

    engine = create_engine(_url, pool_pre_ping=True, pool_recycle=1800)
    kind = "PostgreSQL" if engine.dialect.name.startswith("postgres") else "SQLite"

    def _retry(fn):
        """Run a DB call; retry twice on a dropped connection (Postgres restarts / idle timeouts)."""
        def wrapper(*a, **kw):
            for attempt in range(3):
                try:
                    return fn(*a, **kw)
                except DBAPIError as e:
                    if attempt == 2 or not getattr(e, "connection_invalidated", False) and "connection" not in str(e).lower():
                        raise
                    _log.warning("database connection problem (%s), retrying", type(e).__name__)
                    engine.dispose()
                    time.sleep(0.5 * (attempt + 1))
        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper

    with engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS kv ("
            "scope VARCHAR(100) NOT NULL, k VARCHAR(250) NOT NULL, v TEXT NOT NULL, "
            "PRIMARY KEY (scope, k))"
        ))

    @_retry
    def get(scope, k, default=None):
        with engine.connect() as c:
            r = c.execute(text("SELECT v FROM kv WHERE scope=:s AND k=:k"), {"s": scope, "k": str(k)}).first()
        return json.loads(r[0]) if r else default

    @_retry
    def put(scope, k, value):
        p = {"s": scope, "k": str(k), "v": json.dumps(value)}
        with engine.begin() as c:
            n = c.execute(text("UPDATE kv SET v=:v WHERE scope=:s AND k=:k"), p).rowcount
            if not n:
                c.execute(text("INSERT INTO kv (scope,k,v) VALUES (:s,:k,:v)"), p)

    @_retry
    def delete(scope, k):
        with engine.begin() as c:
            return c.execute(text("DELETE FROM kv WHERE scope=:s AND k=:k"), {"s": scope, "k": str(k)}).rowcount > 0

    @_retry
    def items(scope):
        with engine.connect() as c:
            rows = c.execute(text("SELECT k, v FROM kv WHERE scope=:s"), {"s": scope}).all()
        return {k: json.loads(v) for k, v in rows}

    @_retry
    def scope_keys(scope):
        with engine.connect() as c:
            return [r[0] for r in c.execute(text("SELECT k FROM kv WHERE scope=:s"), {"s": scope}).all()]

    @_retry
    def count():
        """Total number of stored settings (shown in the startup log so you can see data survived the restart)."""
        with engine.connect() as c:
            return c.execute(text("SELECT COUNT(*) FROM kv")).scalar() or 0


# --------------------------------------------------------------------------------------
# Small process-local cache: most group watchers read the same settings on every message.
# Writes invalidate the affected key and its scope listing immediately.
import copy as _copy
import threading as _threading

_CACHE_TTL = max(0.0, float(os.environ.get("DB_CACHE_TTL", "2.0") or 2.0))
_CACHE_MAX = 20000
_CACHE = {}
_CACHE_LOCK = _threading.RLock()

_get_uncached = get
_put_uncached = put
_delete_uncached = delete
_items_uncached = items


def _cache_read(key):
    if not _CACHE_TTL:
        return False, None
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return False, None
        expires, value = entry
        if expires <= now:
            _CACHE.pop(key, None)
            return False, None
        return True, _copy.deepcopy(value)


def _cache_write(key, value):
    if not _CACHE_TTL:
        return
    now = time.monotonic()
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            expired = [k for k, v in _CACHE.items() if v[0] <= now]
            for k in expired:
                _CACHE.pop(k, None)
            if len(_CACHE) >= _CACHE_MAX:
                _CACHE.clear()
        _CACHE[key] = (now + _CACHE_TTL, _copy.deepcopy(value))


def _invalidate_scope(scope):
    with _CACHE_LOCK:
        _CACHE.pop(("items", scope), None)


_MISSING = object()


def get(scope, k, default=None):
    key = ("get", scope, str(k))
    hit, cached = _cache_read(key)
    if hit:
        found, value = cached
        return value if found else default
    value = _get_uncached(scope, k, _MISSING)
    found = value is not _MISSING
    cached = (found, value if found else None)
    _cache_write(key, cached)
    return value if found else default


def put(scope, k, value):
    result = _put_uncached(scope, k, value)
    key = ("get", scope, str(k))
    _cache_write(key, (True, value))
    _invalidate_scope(scope)
    return result


def delete(scope, k):
    result = _delete_uncached(scope, k)
    with _CACHE_LOCK:
        _CACHE.pop(("get", scope, str(k)), None)
    _invalidate_scope(scope)
    return result


def items(scope):
    key = ("items", scope)
    hit, value = _cache_read(key)
    if hit:
        return value
    value = _items_uncached(scope)
    _cache_write(key, value)
    return value


