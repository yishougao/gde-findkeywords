import pytest
from keyword_research.connectors._errors import (
    QuotaExceededError,
    TransientError,
    classify_firecrawl_result,
    firecrawl_search,
)


@pytest.mark.parametrize("status", [401, 402])
def test_quota_exceeded_on_auth_credit_status(status):
    with pytest.raises(QuotaExceededError):
        classify_firecrawl_result({"status": status, "error": "payment_required", "data": None})


@pytest.mark.parametrize("status", [429, 500, 503, 0])
def test_transient_error_on_rate_limit_or_server_error(status):
    with pytest.raises(TransientError):
        classify_firecrawl_result({"status": status, "error": "server_error", "data": None})


def test_success_passes_through_unchanged():
    result = {"status": 200, "error": None, "data": {"web": []}}
    assert classify_firecrawl_result(result) is result


def test_firecrawl_search_retries_once_on_transient_then_raises(monkeypatch):
    calls = []

    def fake_call(key, req, retries=3):
        calls.append(1)
        return {"status": 500, "error": "boom", "data": None}

    from keyword_research.connectors import firecrawl
    monkeypatch.setattr(firecrawl, "call", fake_call)
    monkeypatch.setattr("time.sleep", lambda s: None)

    with pytest.raises(TransientError):
        firecrawl_search("wooden watch box wholesale", limit=3)

    assert len(calls) == 2  # 一次原始调用 + 一次重试


def test_firecrawl_search_quota_exceeded_does_not_retry(monkeypatch):
    calls = []

    def fake_call(key, req, retries=3):
        calls.append(1)
        return {"status": 402, "error": "payment_required", "data": None}

    from keyword_research.connectors import firecrawl
    monkeypatch.setattr(firecrawl, "call", fake_call)
    monkeypatch.setattr("time.sleep", lambda s: None)

    with pytest.raises(QuotaExceededError):
        firecrawl_search("wooden watch box wholesale", limit=3)

    assert len(calls) == 1  # 额度耗尽不重试
