"""_http：opt-in 缓存与 429/5xx 抖动退避。网络层全部 mock，零外网。"""
import io
import urllib.error

import pytest
from keyword_research.connectors import _http


@pytest.fixture(autouse=True)
def _skip_dns(monkeypatch):
    """url_safety_error 默认做真实 DNS 解析（域名 x 不存在会 status 0），
    本文件只关心缓存/退避逻辑，统一跳过解析。"""
    monkeypatch.setattr(_http, "url_safety_error", lambda *a, **k: None)


class _FakeResp(io.BytesIO):
    """模拟 urllib 响应对象（BytesIO + status/geturl/headers）。"""

    def __init__(self, body, status=200, url="https://x/", headers=None):
        super().__init__(body)
        self.status = status
        self._url = url
        self.headers = headers or {"Content-Type": "application/json"}

    def geturl(self):
        return self._url

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeOpener:
    def __init__(self, *responses):
        # 每个元素：要依次抛出/返回的对象
        self._responses = list(responses)
        self.calls = 0

    def open(self, req, timeout=None):
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _mk_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("KW_CACHE_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("KW_CACHE_TTL_DAYS", raising=False)


# ── opt-in 缓存 ─────────────────────────────────────────────────────


def test_cache_disabled_by_default(tmp_path, monkeypatch):
    # 不传 cache_connector：两次请求都打到网络（默认行为零变化）。
    _mk_cache(monkeypatch, tmp_path)
    opener = _FakeOpener(_FakeResp(b"[]"), _FakeResp(b"[]"))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)
    _http.get("https://x/?q=a")
    _http.get("https://x/?q=a")
    assert opener.calls == 2


def test_cache_hit_skips_network(tmp_path, monkeypatch):
    _mk_cache(monkeypatch, tmp_path)
    opener = _FakeOpener(_FakeResp(b'{"ok":1}'))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)

    first = _http.get("https://x/?q=a", cache_connector="suggest")
    second = _http.get("https://x/?q=a", cache_connector="suggest")

    assert opener.calls == 1  # 第二次没打网络
    assert first["body"] == b'{"ok":1}'
    assert second["body"] == b'{"ok":1}'
    assert second["from_cache"] is True
    assert first.get("from_cache") is None


def test_cache_namespaced_per_connector(tmp_path, monkeypatch):
    # 同 URL 不同 connector 各查一次（opt-in 命名空间隔离）。
    _mk_cache(monkeypatch, tmp_path)
    opener = _FakeOpener(_FakeResp(b"{}"), _FakeResp(b"{}"))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)
    _http.get("https://x/?q=a", cache_connector="suggest")
    _http.get("https://x/?q=a", cache_connector="serp")
    assert opener.calls == 2


def test_error_responses_not_cached(tmp_path, monkeypatch):
    # 4xx 不缓存：下一次必须重新打网络。
    _mk_cache(monkeypatch, tmp_path)
    err = urllib.error.HTTPError(
        "https://x/?q=a", 500, "boom", {}, io.BytesIO(b"err")
    )
    opener = _FakeOpener(err, _FakeResp(b'{"ok":1}'))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)
    monkeypatch.setattr("time.sleep", lambda s: None)

    r1 = _http.get("https://x/?q=a", cache_connector="suggest", retries=1)
    r2 = _http.get("https://x/?q=a", cache_connector="suggest", retries=1)

    assert r1["status"] == 500
    assert r2["status"] == 200  # 第一次没被缓存，重新拿到了
    assert opener.calls == 2


def test_post_requests_never_cached(tmp_path, monkeypatch):
    # 带 data 的 POST 每次语义不同，绝不读写缓存。
    _mk_cache(monkeypatch, tmp_path)
    opener = _FakeOpener(_FakeResp(b"{}"), _FakeResp(b"{}"))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)
    _http.get("https://x/", data=b"k=v", cache_connector="serp")
    _http.get("https://x/", data=b"k=v", cache_connector="serp")
    assert opener.calls == 2


# ── 429/5xx 抖动退避 ────────────────────────────────────────────────


def test_5xx_retries_with_backoff_then_succeeds(monkeypatch):
    # 500 重试（原实现只重试 429/503），sleep 被 mock 不真等。
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    err = urllib.error.HTTPError("https://x/", 500, "boom", {}, io.BytesIO(b""))
    opener = _FakeOpener(err, err, _FakeResp(b"ok"))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)

    r = _http.get("https://x/", retries=3)

    assert r["status"] == 200
    assert opener.calls == 3
    assert len(sleeps) == 2  # 两次退避


def test_backoff_is_jittered_not_deterministic(monkeypatch):
    # 同样的 attempt，两次退避时长应不同（抖动生效）。
    recorded = []
    monkeypatch.setattr("time.sleep", lambda s: recorded.append(s))
    opener_calls = []

    def make_opener(*a, **k):
        class O:
            def open(self, req, timeout=None):
                opener_calls.append(1)
                if len(opener_calls) < 4:
                    raise urllib.error.HTTPError(
                        "https://x/", 429, "slow down", {}, io.BytesIO(b"")
                    )
                return _FakeResp(b"ok")
        return O()

    monkeypatch.setattr(_http, "_build_opener", make_opener)
    # 跑两轮 429->429->200，比较两轮第一次退避
    _http.get("https://x/", retries=3)
    opener_calls.clear()
    _http.get("https://x/", retries=3)

    assert len(recorded) == 4
    assert recorded[0] != recorded[2]  # 抖动：同 attempt 两次时长不同


def test_retry_after_still_honored_as_lower_bound(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    err = urllib.error.HTTPError(
        "https://x/", 429, "slow", {"Retry-After": "7"}, io.BytesIO(b"")
    )
    opener = _FakeOpener(err, _FakeResp(b"ok"))
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)

    _http.get("https://x/", retries=2)

    # 抖动随机但绝不低于 Retry-After=7，也不超过上限
    assert 7 <= sleeps[0] <= _http.DEFAULT_MAX_RETRY_AFTER


def test_4xx_other_than_429_not_retried(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    err = urllib.error.HTTPError("https://x/", 404, "nope", {}, io.BytesIO(b""))
    opener = _FakeOpener(err)
    monkeypatch.setattr(_http, "_build_opener", lambda *a, **k: opener)

    r = _http.get("https://x/", retries=3)

    assert r["status"] == 404
    assert opener.calls == 1  # 404 不重试
    assert sleeps == []
