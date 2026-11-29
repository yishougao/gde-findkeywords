import pytest
from keyword_research.pipeline import score
from keyword_research.connectors._errors import QuotaExceededError, TransientError


def _run_state(openpagerank_key=None):
    return {"firecrawl_degraded": False, "openpagerank_key": openpagerank_key}


def test_extract_competitor_domains_from_data_web_shape():
    result = {"data": {"web": [
        {"url": "https://competitor-a.com/products/x"},
        {"url": "https://competitor-b.com/y"},
        {"url": "https://competitor-a.com/products/x"},  # 重复，去重
    ]}}
    domains = score.extract_competitor_domains(result)
    assert domains == ["competitor-a.com", "competitor-b.com"]


def test_extract_competitor_domains_defensive_fallback_on_unknown_shape():
    result = {"data": {"unexpected_key": "not a list"}}
    assert score.extract_competitor_domains(result) == []
    assert score.extract_competitor_domains({}) == []
    assert score.extract_competitor_domains(None) == []


def test_extract_competitor_domains_skips_non_string_url_field():
    result = {"data": {"web": [
        {"url": 123},
        {"url": {"nested": "dict"}},
        {"url": True},
        {"url": "https://valid-domain.com/x"},
    ]}}
    domains = score.extract_competitor_domains(result)
    assert domains == ["valid-domain.com"]


def test_score_candidate_success_marks_measured(monkeypatch):
    def fake_search(query, limit=5):
        return {"status": 200, "error": None, "data": {"web": [{"url": "https://a.com/x"}]}}

    monkeypatch.setattr(score, "firecrawl_search", fake_search)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    cand = {"text": "wooden watch box wholesale"}
    result = score.score_candidate(cand, _run_state())

    assert result["difficulty_label"] == "Measured"
    assert result["signals"]["firecrawl"]["status"] == "ok"
    assert result["signals"]["firecrawl"]["competitor_domains"] == ["a.com"]


def test_score_candidate_success_with_zero_domains_marks_estimated(monkeypatch):
    # HTTP 200 但结果集为空（真实网络下确认过：Firecrawl 会在软限流时返回这种
    # "成功但没内容"的响应）不能标 Measured——那会让人工审核把"不知道"读成
    # "已验证：没有竞品"。status 仍然是 ok（HTTP 调用本身确实成功了），但
    # difficulty_label 要降级为 Estimated。
    def fake_search(query, limit=5):
        return {"status": 200, "error": None, "data": {"web": []}}

    monkeypatch.setattr(score, "firecrawl_search", fake_search)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    result = score.score_candidate({"text": "wooden watch box wholesale"}, _run_state())

    assert result["difficulty_label"] == "Estimated"
    assert result["signals"]["firecrawl"]["status"] == "ok"


def test_score_candidate_records_quota_warning_in_run_state(monkeypatch):
    # usage_ledger.record_call 返回 True 表示这个 connector 本月调用已经过了
    # 80% 免费额度——这个信号必须被存下来（run_state 是跨候选词共享的运行期
    # 状态），否则算了也是白算，main.py 永远拿不到它去提示用户（tasks.md 3.5）。
    def fake_search(query, limit=5):
        return {"status": 200, "error": None, "data": {"web": [{"url": "https://a.com/x"}]}}

    monkeypatch.setattr(score, "firecrawl_search", fake_search)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: True)

    run_state = _run_state()
    score.score_candidate({"text": "wooden watch box wholesale"}, run_state)

    assert "firecrawl" in run_state.get("quota_warnings", set())


def test_score_candidate_quota_exceeded_degrades_and_flags_run_state(monkeypatch):
    def raising_search(query, limit=5):
        raise QuotaExceededError("out of credits")

    monkeypatch.setattr(score, "firecrawl_search", raising_search)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    run_state = _run_state()
    result = score.score_candidate({"text": "wooden watch box supplier"}, run_state)

    assert result["difficulty_label"] == "Estimated"
    assert result["signals"]["firecrawl"]["status"] == "quota_exceeded"
    assert run_state["firecrawl_degraded"] is True


def test_score_candidate_skips_firecrawl_when_run_already_degraded(monkeypatch):
    calls = []
    monkeypatch.setattr(score, "firecrawl_search", lambda *a, **k: calls.append(1))

    run_state = _run_state()
    run_state["firecrawl_degraded"] = True
    result = score.score_candidate({"text": "wooden watch box custom"}, run_state)

    assert calls == []  # 已降级后不再尝试调用
    assert result["difficulty_label"] == "Estimated"
    assert result["signals"]["firecrawl"]["status"] == "skipped_degraded"


def test_score_candidate_transient_error_marks_single_candidate_estimated(monkeypatch):
    def raising_search(query, limit=5):
        raise TransientError("still failing after retry")

    monkeypatch.setattr(score, "firecrawl_search", raising_search)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    run_state = _run_state()
    result = score.score_candidate({"text": "wooden watch box OEM"}, run_state)

    assert result["difficulty_label"] == "Estimated"
    assert result["signals"]["firecrawl"]["status"] == "transient_failure_after_retry"
    assert run_state["firecrawl_degraded"] is False  # 瞬时错误不影响后续候选词


def test_score_category_context_measured_when_article_found(monkeypatch):
    monkeypatch.setattr(
        score.pageviews, "series",
        lambda article, **k: {"total": 12345, "error": None},
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    ctx = score.score_category_context("Wooden watch box", _run_state())
    assert ctx["status"] == "ok"
    assert ctx["total_views"] == 12345
    assert ctx["source"] == "Wikimedia Pageviews"


def test_score_category_context_passes_explicit_date_range(monkeypatch):
    # 空字符串 start/end 会拼出 .../monthly// 双斜杠 URL，真实 Wikimedia API
    # 无法解析——必须显式算出 (start, end) 再传给 pageviews.series。
    captured = {}

    def fake_series(article, **kwargs):
        captured.update(kwargs)
        return {"total": 1, "error": None}

    monkeypatch.setattr(score.pageviews, "series", fake_series)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    score.score_category_context("Wooden watch box", _run_state())

    assert captured.get("start")
    assert captured.get("end")
    assert captured["start"] != ""
    assert captured["end"] != ""


def test_score_category_context_not_found_when_no_article(monkeypatch):
    monkeypatch.setattr(
        score.pageviews, "series",
        lambda article, **k: {"total": 0, "error": "no data"},
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    ctx = score.score_category_context("Wooden watch box", _run_state())
    assert ctx["status"] == "not_found"
