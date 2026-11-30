"""serp_searxng：解析、env 配置、缓存接入。网络层 mock 到 _http.get_json。"""
import pytest
from keyword_research.connectors import serp_searxng


def _payload(n=3):
    return {
        "results": [
            {"url": f"https://site{i}.com/page", "title": f"Title {i}",
             "content": f"Snippet {i}"}
            for i in range(1, n + 1)
        ]
    }


def _fake_get_json(monkeypatch, payload=None, status=200, error=None,
                   seen=None, from_cache=False):
    def fake(url, **kw):
        if seen is not None:
            seen.append((url, kw))
        return {"status": status, "error": error, "json": payload,
                "from_cache": from_cache}
    monkeypatch.setattr(serp_searxng._http, "get_json", fake)


@pytest.fixture(autouse=True)
def _searxng_env(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://127.0.0.1:8888")


# ── parse_results ───────────────────────────────────────────────────


def test_parse_results_extracts_top_n_with_rank_and_domain():
    results = serp_searxng.parse_results(_payload(15), top_n=10)
    assert len(results) == 10
    assert results[0]["rank"] == 1
    assert results[9]["rank"] == 10
    assert results[0]["url"] == "https://site1.com/page"
    assert results[0]["title"] == "Title 1"
    assert results[0]["snippet"] == "Snippet 1"
    assert results[0]["domain"] == "site1.com"


def test_parse_results_defensive():
    assert serp_searxng.parse_results(None) == []
    assert serp_searxng.parse_results("nope") == []
    assert serp_searxng.parse_results({"results": "not a list"}) == []
    # 条目缺 url / 非 dict 被跳过，rank 连续
    out = serp_searxng.parse_results(
        {"results": [{"title": "no url"}, "junk",
                     {"url": "https://ok.com/", "title": "ok"}]}
    )
    assert len(out) == 1
    assert out[0]["rank"] == 1
    assert out[0]["domain"] == "ok.com"


# ── search：env、allow_private、缓存接入 ────────────────────────────


def test_search_passes_allow_private_and_cache(monkeypatch):
    # 本地 SearXNG 是 loopback，必须 allow_private=True（见模块 docstring）
    seen = []
    _fake_get_json(monkeypatch, _payload(8), seen=seen)

    result = serp_searxng.search("wooden watch box", top_n=5)

    url, kw = seen[0]
    assert url.startswith("http://127.0.0.1:8888/search?")
    assert "q=wooden" in url and "format=json" in url
    assert kw["allow_private"] is True
    assert kw["cache_connector"] == "serp_searxng"
    assert result["count"] == 5
    assert result["status"] == 200
    assert result["configured"] is True


def test_search_without_env_returns_error_without_network(monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    seen = []
    _fake_get_json(monkeypatch, _payload(), seen=seen)

    result = serp_searxng.search("anything")

    assert seen == []  # 没配置就不发请求
    assert result["configured"] is False
    assert result["count"] == 0
    assert "SEARXNG_URL" in result["error"]


def test_search_rejects_non_http_scheme(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "file:///etc/passwd")
    seen = []
    _fake_get_json(monkeypatch, _payload(), seen=seen)

    result = serp_searxng.search("x")

    assert seen == []
    assert result["configured"] is False
    assert "http" in result["error"]


def test_search_http_error_reported_not_raised(monkeypatch):
    _fake_get_json(monkeypatch, None, status=502, error="HTTP 502")

    result = serp_searxng.search("x")

    assert result["status"] == 502
    assert result["count"] == 0
    assert result["error"] == "HTTP 502"


def test_search_invalid_json_reported(monkeypatch):
    _fake_get_json(monkeypatch, None, status=200, error=None)

    result = serp_searxng.search("x")

    assert result["error"] == "invalid SearXNG JSON response"
    assert result["results"] == []


def test_search_trailing_slash_in_env_normalized(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://10.0.0.5:8888/")
    seen = []
    _fake_get_json(monkeypatch, _payload(1), seen=seen)

    serp_searxng.search("x")

    assert seen[0][0].startswith("http://10.0.0.5:8888/search?")
