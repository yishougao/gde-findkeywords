"""_cache：SQLite 响应缓存。全部指向 tmp_path，不碰真实 .cache/。"""
import time

from keyword_research.connectors import _cache


def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv(_cache.CACHE_DB_ENV, str(tmp_path / "kw_cache.db"))
    monkeypatch.delenv(_cache.TTL_ENV, raising=False)


def test_set_then_get_roundtrip(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    payload = {"status": 200, "suggestions": ["wooden watch box"]}
    assert _cache.set("suggest", "https://x/?q=a", payload) is True
    assert _cache.get("suggest", "https://x/?q=a") == payload


def test_miss_returns_none(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    assert _cache.get("suggest", "never-written") is None


def test_connector_namespace_isolated(monkeypatch, tmp_path):
    # 同一 query_key 不同 connector 不串数据（opt-in 设计的命名空间保证）。
    _isolated(monkeypatch, tmp_path)
    _cache.set("suggest", "k", {"who": "suggest"})
    assert _cache.get("serp", "k") is None


def test_expired_entry_returns_none_and_is_deleted(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    _cache.set("suggest", "k", {"v": 1})
    # 手动把时间戳拨到 TTL 之前，模拟过期（不真的等 14 天）。
    import sqlite3
    db = tmp_path / "kw_cache.db"
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            "UPDATE responses SET cached_at = ? WHERE query_key = 'k'",
            (time.time() - 15 * 86400,),
        )
    assert _cache.get("suggest", "k") is None
    # 惰性清理：过期行已被删除
    with sqlite3.connect(str(db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0] == 0


def test_ttl_env_override(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    monkeypatch.setenv(_cache.TTL_ENV, "0.00001")  # ~0.86 秒
    _cache.set("suggest", "k", {"v": 1})
    time.sleep(1.0)
    assert _cache.get("suggest", "k") is None


def test_invalid_ttl_disables_cache_silently(monkeypatch, tmp_path):
    # 非法 env 不抛异常：读返回未命中、写返回 False（缓存是优化不是依赖）。
    _isolated(monkeypatch, tmp_path)
    monkeypatch.setenv(_cache.TTL_ENV, "not-a-number")
    assert _cache.get("suggest", "k") is None
    assert _cache.set("suggest", "k", {"v": 1}) is False


def test_write_failure_returns_false(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    # 指向一个不可创建的路径（文件当目录用），set 必须吞异常返回 False。
    blocker = tmp_path / "blocker"
    blocker.write_text("not a dir", encoding="utf-8")
    monkeypatch.setenv(_cache.CACHE_DB_ENV, str(blocker / "nested" / "kw.db"))
    assert _cache.set("suggest", "k", {"v": 1}) is False
    assert _cache.get("suggest", "k") is None


def test_corrupt_payload_returns_none(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path)
    import sqlite3
    _cache.set("suggest", "k", {"v": 1})
    with sqlite3.connect(str(tmp_path / "kw_cache.db")) as conn:
        conn.execute(
            "UPDATE responses SET payload = 'not-json' WHERE query_key = 'k'"
        )
    assert _cache.get("suggest", "k") is None
