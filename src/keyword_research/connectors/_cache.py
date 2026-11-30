"""connectors/_cache.py — 本地 SQLite 响应缓存（自研，stdlib sqlite3）。

目的：
- 防重复请求：同样的 (connector, query_key) 在 TTL 内直接读本地，不再上网；
- 断点续传：跑到一半断网/被限流，已拿到的响应都在本地，重跑只补缺失部分。

设计约束：
- 零第三方依赖（项目纪律 dependencies = []），sqlite3 在标准库内；
- 缓存读写绝不允许把请求搞挂——所有异常吞掉降级为"未命中"（缓存是优化，
  不是正确性依赖）；
- 只存 JSON 可序列化的响应载荷（suggest / SERP 这类 GET JSON 端点），
  由调用方（_http.get 的 cache_connector 参数）显式 opt-in，默认不缓存。

安全：本文件不做任何网络 I/O；.cache/ 目录已进 .gitignore。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

# TTL 默认 14 天，可用 env 覆盖（读取时求值，保证 cli.main 的 load_env_file
# 之后再读 .env 才生效——与 seed.SCRAPER_OUTPUT_ROOT 同一坑位的解法）。
DEFAULT_TTL_DAYS = 14
TTL_ENV = "KW_CACHE_TTL_DAYS"
# 缓存放 CWD 下 .cache/（运行目录即配置目录，headless 部署同 .env 约定）。
# 测试用 KW_CACHE_DB 指到 tmp_path，互不污染。
CACHE_DB_ENV = "KW_CACHE_DB"
DEFAULT_CACHE_DB = ".cache/kw_cache.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    connector  TEXT NOT NULL,
    query_key  TEXT NOT NULL,
    payload    TEXT NOT NULL,   -- json.dumps 的响应载荷
    cached_at  REAL NOT NULL,   -- time.time()
    PRIMARY KEY (connector, query_key)
)
"""


class _CacheDisabled(Exception):
    """内部信号：env 配置非法时禁用缓存（不写不读，静默降级）。"""


def _db_path() -> Path:
    override = os.environ.get(CACHE_DB_ENV, "").strip()
    return Path(override) if override else Path(DEFAULT_CACHE_DB)


def _ttl_seconds() -> float:
    raw = os.environ.get(TTL_ENV, "").strip()
    if not raw:
        return DEFAULT_TTL_DAYS * 86400
    try:
        days = float(raw)
    except ValueError:
        raise _CacheDisabled("invalid %s: %r" % (TTL_ENV, raw))
    if days <= 0:
        raise _CacheDisabled("%s must be > 0" % TTL_ENV)
    return days * 86400


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # timeout 防并发写直接抛 database is locked；WAL 读写不互斥。
    conn = sqlite3.connect(str(db_path), timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(_SCHEMA)
    return conn


def get(connector: str, query_key: str) -> dict | None:
    """命中返回载荷 dict，未命中/过期/任何异常返回 None。

    过期条目顺手删除（惰性清理，不需要定时任务）。
    """
    try:
        ttl = _ttl_seconds()
        db_path = _db_path()
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT payload, cached_at FROM responses "
                "WHERE connector = ? AND query_key = ?",
                (connector, query_key),
            ).fetchone()
            if row is None:
                return None
            payload, cached_at = row
            if time.time() - cached_at > ttl:
                conn.execute(
                    "DELETE FROM responses WHERE connector = ? AND query_key = ?",
                    (connector, query_key),
                )
                return None
            return json.loads(payload)
    except _CacheDisabled:
        return None
    except (sqlite3.Error, OSError, ValueError, json.JSONDecodeError):
        # 缓存损坏/锁死/磁盘问题一律视为未命中，绝不向上抛。
        return None


def set(connector: str, query_key: str, payload: dict) -> bool:
    """写入一条缓存。失败返回 False，绝不抛异常。"""
    try:
        ttl = _ttl_seconds()
        db_path = _db_path()
        with _connect(db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO responses "
                "(connector, query_key, payload, cached_at) "
                "VALUES (?, ?, ?, ?)",
                (connector, query_key, json.dumps(payload, ensure_ascii=False),
                 time.time()),
            )
            # 写入时顺带清理过期行，库不会无限膨胀。
            conn.execute(
                "DELETE FROM responses WHERE cached_at < ?",
                (time.time() - ttl,),
            )
        return True
    except _CacheDisabled:
        return False
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return False


def stats() -> dict:
    """诊断用：条目数与库路径（不抛异常）。"""
    try:
        with _connect(_db_path()) as conn:
            count = conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        return {"entries": count, "db": str(_db_path())}
    except (sqlite3.Error, OSError, ValueError):
        return {"entries": 0, "db": str(_db_path())}
