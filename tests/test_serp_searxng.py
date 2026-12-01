"""serp_searxng：解析、env 配置、缓存接入 + score 回退链接入。
网络层 mock 到 _http.get_json / connector 层。"""
import json
from types import SimpleNamespace

import pytest
from keyword_research.connectors import serp_searxng
from keyword_research.connectors._errors import QuotaExceededError
from keyword_research.pipeline import opportunity, report, score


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


# ── is_configured ───────────────────────────────────────────────────


def test_is_configured_true_with_env():
    # autouse _searxng_env 已设 http env
    assert serp_searxng.is_configured() is True


def test_is_configured_false_without_env(monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    assert serp_searxng.is_configured() is False


def test_is_configured_false_on_bad_scheme(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "file:///etc/passwd")
    assert serp_searxng.is_configured() is False


# ── score 回退链：serper → searxng → firecrawl ──────────────────────


def _run_state(**over):
    state = {"firecrawl_degraded": False, "serper_key": None, "searxng": True,
             "openpagerank_key": None, "transient_streak": 0,
             "empty_streak": 0, "degrade_reason": None}
    state.update(over)
    return state


def _sx_ok(query, **kw):
    return {"query": query, "status": 200, "configured": True, "error": None,
            "results": [{"url": "https://competitor.com/x",
                         "domain": "competitor.com"}]}


def test_score_uses_searxng_when_no_serper_key(monkeypatch):
    monkeypatch.setattr(score, "serp_searxng", SimpleNamespace(search=_sx_ok))
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    result = score.score_candidate({"text": "bg remover"}, _run_state())

    assert result["signals"]["searxng"]["status"] == "ok"
    assert result["signals"]["searxng"]["source"] == "self-hosted SearXNG"
    assert result["signals"]["searxng"]["competitor_domains"] == ["competitor.com"]
    assert result["difficulty_label"] == "Measured"
    assert "firecrawl" not in result["signals"]


def test_serper_quota_falls_back_to_searxng(monkeypatch):
    # Serper 免费 2500 次用尽 → SearXNG 接手余下的词，不熔断整轮
    def raise_quota(query, key=None, **kw):
        raise QuotaExceededError("out of credits")

    sx_calls = []

    def fake_sx(query, **kw):
        sx_calls.append(query)
        return _sx_ok(query)

    monkeypatch.setattr(score, "serper", SimpleNamespace(search=raise_quota))
    monkeypatch.setattr(score, "serp_searxng", SimpleNamespace(search=fake_sx))
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    state = _run_state(serper_key="key-1")
    first = score.score_candidate({"text": "x"}, state)

    assert first["signals"]["serper"]["status"] == "quota_exceeded"
    assert first["difficulty_label"] == "Estimated"
    assert state["firecrawl_degraded"] is False  # 没熔断，切源了
    assert state["serp_source"] == "searxng"

    second = score.score_candidate({"text": "y"}, state)
    assert sx_calls == ["y"]  # 当词不重试，余下的词走 SearXNG
    assert second["signals"]["searxng"]["status"] == "ok"
    assert second["difficulty_label"] == "Measured"


def test_searxng_down_falls_back_to_firecrawl(monkeypatch):
    # 实例不可达（非 200）→ 当词失败，余下的词走 Firecrawl，不熔断整轮
    def sx_down(query, **kw):
        return {"query": query, "status": 502, "configured": True,
                "error": "HTTP 502", "results": []}

    fc_calls = []

    def fake_fc(query, limit=5):
        fc_calls.append(query)
        return {"status": 200, "error": None,
                "data": {"web": [{"url": "https://f.com/x"}]}}

    monkeypatch.setattr(score, "serp_searxng", SimpleNamespace(search=sx_down))
    monkeypatch.setattr(score, "firecrawl_search", fake_fc)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    state = _run_state()
    first = score.score_candidate({"text": "x"}, state)

    assert first["signals"]["searxng"]["status"] == "transient_failure_after_retry"
    assert first["difficulty_label"] == "Estimated"
    assert state["serp_source"] == "firecrawl"
    assert state["firecrawl_degraded"] is False

    second = score.score_candidate({"text": "y"}, state)
    assert fc_calls == ["y"]
    assert second["signals"]["firecrawl"]["status"] == "ok"
    assert second["difficulty_label"] == "Measured"


def test_searxng_empty_streak_falls_back_not_circuit_break(monkeypatch):
    # 自托管实例持续 200-空（EMPTY_STREAK_LIMIT 次）→ 切 Firecrawl，
    # 而不是像 Firecrawl 自己空响应那样熔断整轮
    def sx_empty(query, **kw):
        return {"query": query, "status": 200, "configured": True,
                "error": None, "results": []}

    def fake_fc(query, limit=5):
        return {"status": 200, "error": None,
                "data": {"web": [{"url": "https://f.com/x"}]}}

    monkeypatch.setattr(score, "serp_searxng", SimpleNamespace(search=sx_empty))
    monkeypatch.setattr(score, "firecrawl_search", fake_fc)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    state = _run_state()
    for i in range(score.EMPTY_STREAK_LIMIT):
        score.score_candidate({"text": f"w{i}"}, state)

    assert state["serp_source"] == "firecrawl"
    assert state["firecrawl_degraded"] is False
    assert state["empty_streak"] == 0  # 切源时清零，Firecrawl 自己的计数重新来

    last = score.score_candidate({"text": "z"}, state)
    assert "firecrawl" in last["signals"]


def test_downstream_reads_searxng_signal_slot():
    # report._serp_signal 与 opportunity 的回退链都要认 searxng 槽位
    signals = {"searxng": {"status": "ok", "competitor_domain_count": 3,
                           "competitor_domains": [
                               "reddit.com", "a.com", "b.com"]}}
    cand = {"text": "kw", "intent_tags": ["BOFU"],
            "difficulty_label": "Measured", "signals": signals}
    opportunity.score_opportunity(cand)
    # 0.5(.reddit) + 1 + 1 = 2.5 → 3 / (1 + 2.5) = 0.86
    assert cand["opportunity"] == 0.86

    out = report.render_competitor_signals_md(
        "c", [{"text": "kw", "signals": signals}], {"status": "not_found"})
    assert "a.com" in out


# ── cli 接线：env → run_state ───────────────────────────────────────


def test_cli_run_wires_searxng_into_score(tmp_path, monkeypatch):
    # 端到端：SEARXNG_URL 配置后，score 全程用 searxng 槽位，不碰 firecrawl
    from keyword_research import cli

    monkeypatch.setenv("SEARXNG_URL", "http://127.0.0.1:8888")
    monkeypatch.setattr(cli, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(cli.suggest, "suggest", lambda q, **k: {"suggestions": []})
    monkeypatch.setattr(score, "serp_searxng", SimpleNamespace(search=_sx_ok))
    monkeypatch.setattr(
        score, "firecrawl_search",
        lambda q, limit=5: (_ for _ in ()).throw(
            AssertionError("配置了 SearXNG 就不该走 firecrawl")))
    monkeypatch.setattr(score.pageviews, "series",
                        lambda a, **k: {"total": 0, "error": "no data"})
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")

    exit_code = cli.main([
        "--category", "wooden-watch-box", "--output-dir", str(tmp_path), "--json",
    ])

    assert exit_code == 0
    candidates = json.loads(
        (tmp_path / "wooden-watch-box" / "candidates.json").read_text(encoding="utf-8")
    )
    assert candidates
    assert all("searxng" in c["signals"] for c in candidates)
