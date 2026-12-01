"""Serper 连接器 + score 的 Serper 优先路径（全 mock，零真实网络，零烧额度）。

conftest 的 autouse fixture 已把 SERPER_API_KEY 置空——本文件的用例要么
直接给 search() 传 key，要么自己 setenv 覆盖，绝不触碰仓库 .env 的真 key。
"""
import json
from types import SimpleNamespace

import pytest

from keyword_research.connectors import serper
from keyword_research.connectors._errors import QuotaExceededError, TransientError
from keyword_research.pipeline import opportunity, report, score


def _response(status, payload=None, error=None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    return {"status": status, "url": serper.SEARCH_URL, "headers": {},
            "body": body, "error": error, "truncated": False}


def _patch(monkeypatch, http_get, cache_get=None, cache_set=None):
    """替换 serper 模块内的 _http/_cache 引用（只影响本模块，不碰真实实现）。"""
    monkeypatch.setattr(serper, "_http", SimpleNamespace(get=http_get))
    monkeypatch.setattr(serper, "_cache", SimpleNamespace(
        get=cache_get or (lambda connector, query: None),
        set=cache_set or (lambda connector, query, payload: True),
    ))


def _run_state(serper_key="key-1"):
    return {"firecrawl_degraded": False, "serper_key": serper_key,
            "openpagerank_key": None, "transient_streak": 0,
            "empty_streak": 0, "degrade_reason": None}


# ── 连接器 ────────────────────────────────────────────────────────────

def test_search_posts_with_api_key_and_normalizes_organic(monkeypatch):
    seen = {}

    def fake_get(url, **kw):
        seen["url"], seen["kw"] = url, kw
        return _response(200, {"organic": [
            {"link": "https://a.com/x", "title": "A", "snippet": "s"},
            {"title": "missing link — 跳过"},
            {"link": "https://b.com/y"},
        ]})

    _patch(monkeypatch, fake_get)
    result = serper.search("background remover", key="k-123")

    assert seen["url"] == serper.SEARCH_URL
    assert seen["kw"]["headers"]["X-API-KEY"] == "k-123"
    body = json.loads(seen["kw"]["data"].decode("utf-8"))
    assert body == {"q": "background remover", "num": serper.DEFAULT_NUM}
    assert [o["url"] for o in result["organic"]] == [
        "https://a.com/x", "https://b.com/y",
    ]
    assert result["organic"][0]["rank"] == 1
    assert result["error"] is None


def test_missing_key_raises_not_configured(monkeypatch):
    monkeypatch.delenv(serper.ENV_KEY, raising=False)
    with pytest.raises(serper.SerperNotConfigured):
        serper.search("q")


@pytest.mark.parametrize("status", [401, 402, 403])
def test_auth_status_raises_quota_exceeded(monkeypatch, status):
    # key 无效/额度耗尽 → 整轮降级语义（与 firecrawl 401/402 同款）
    _patch(monkeypatch, lambda url, **kw: _response(status, {"message": "bad"}))
    with pytest.raises(QuotaExceededError):
        serper.search("q", key="bad")


@pytest.mark.parametrize("status", [429, 500, 0])
def test_transient_status_raises_transient(monkeypatch, status):
    _patch(monkeypatch, lambda url, **kw: _response(
        status, error="network down" if status == 0 else None))
    with pytest.raises(TransientError):
        serper.search("q", key="k")


def test_non_json_success_body_raises_transient(monkeypatch):
    _patch(monkeypatch, lambda url, **kw: {
        "status": 200, "url": serper.SEARCH_URL, "headers": {},
        "body": b"<html>not json</html>", "error": None, "truncated": False,
    })
    with pytest.raises(TransientError):
        serper.search("q", key="k")


def test_cache_hit_skips_http(monkeypatch):
    calls = []
    cached = {"query": "q", "status": 200, "error": None,
              "organic": [{"url": "https://c.com/", "title": "",
                           "snippet": "", "rank": 1}]}
    _patch(monkeypatch,
           http_get=lambda *a, **k: calls.append(1),
           cache_get=lambda connector, query: cached if query == "q" else None)

    result = serper.search("q", key="k")

    assert calls == []  # TTL 内重跑零消耗
    assert result["from_cache"] is True
    assert result["organic"][0]["url"] == "https://c.com/"


def test_successful_search_writes_cache(monkeypatch):
    stored = {}
    _patch(monkeypatch,
           http_get=lambda url, **kw: _response(200, {"organic": []}),
           cache_set=lambda connector, query, payload: stored.update(
               {(connector, query): payload}))

    serper.search("fresh query", key="k")

    assert ("serper", "fresh query") in stored


# ── score 集成 ────────────────────────────────────────────────────────

def test_score_uses_serper_when_key_present(monkeypatch):
    calls = []

    def fake_search(query, key=None, **kw):
        calls.append((query, key))
        return {"query": query, "status": 200, "error": None,
                "organic": [{"url": "https://competitor.com/x", "title": "",
                             "snippet": "", "rank": 1}]}

    monkeypatch.setattr(score, "serper", SimpleNamespace(search=fake_search))
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    result = score.score_candidate({"text": "bg remover"}, _run_state())

    assert calls == [("bg remover", "key-1")]
    assert result["difficulty_label"] == "Measured"
    assert result["signals"]["serper"]["status"] == "ok"
    assert result["signals"]["serper"]["source"] == "serper.dev Google SERP"
    assert result["signals"]["serper"]["competitor_domains"] == ["competitor.com"]
    assert "firecrawl" not in result["signals"]


def test_score_without_key_keeps_firecrawl_path(monkeypatch):
    # 未配置 key → 仍走 Firecrawl keyless（付费源是增强，不是必需）
    monkeypatch.setattr(score, "firecrawl_search",
                        lambda q, limit=5: {"status": 200, "error": None,
                                            "data": {"web": [
                                                {"url": "https://f.com/x"}]}})
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    result = score.score_candidate({"text": "x"}, _run_state(serper_key=None))

    assert result["signals"]["firecrawl"]["status"] == "ok"
    assert "serper" not in result["signals"]


def test_score_serper_quota_degrades_whole_run(monkeypatch):
    def raise_quota(query, key=None, **kw):
        raise QuotaExceededError("out of credits")

    monkeypatch.setattr(score, "serper", SimpleNamespace(search=raise_quota))
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    state = _run_state()
    first = score.score_candidate({"text": "x"}, state)
    rest = score.score_candidate({"text": "y"}, state)

    assert state["firecrawl_degraded"] is True
    assert state["degrade_reason"] == "quota_exceeded"
    assert first["signals"]["serper"]["status"] == "quota_exceeded"
    assert rest["signals"]["serper"]["status"] == "skipped_degraded"
    assert rest["difficulty_label"] == "Estimated"


def test_score_serper_transient_marks_single_candidate(monkeypatch):
    def raise_transient(query, key=None, **kw):
        raise TransientError("429 after retry")

    monkeypatch.setattr(score, "serper", SimpleNamespace(search=raise_transient))
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    state = _run_state()
    result = score.score_candidate({"text": "x"}, state)

    assert result["signals"]["serper"]["status"] == "transient_failure_after_retry"
    assert state["firecrawl_degraded"] is False  # 单词降级，不熔断


# ── 下游读取（信号槽位回退）────────────────────────────────────────────

def test_report_renders_serper_signal_domains():
    candidates = [{"text": "kw", "signals": {"serper": {
        "status": "ok", "competitor_domain_count": 1,
        "competitor_domains": ["x.com"]}}}]

    out = report.render_competitor_signals_md("c", candidates,
                                              {"status": "not_found"})
    assert "x.com" in out


def test_opportunity_scores_from_serper_signal():
    cand = {"text": "kw", "intent_tags": ["BOFU"],
            "difficulty_label": "Measured",
            "signals": {"serper": {"competitor_domain_count": 3}}}

    opportunity.score_opportunity(cand)

    assert cand["opportunity"] == 0.75  # 3 / (1 + 3)
    assert cand["opportunity_evidence"] == "Calculated"
