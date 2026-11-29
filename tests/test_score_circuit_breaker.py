"""429 持续限流的熔断：单次抖动只降级当前词（原行为），连续失败熔断整轮。"""
from keyword_research.connectors._errors import TransientError
from keyword_research.pipeline import score


def _run_state():
    return {"firecrawl_degraded": False, "openpagerank_key": None,
            "transient_streak": 0, "degrade_reason": None}


def _fake(monkeypatch, fn):
    monkeypatch.setattr(score, "firecrawl_search", fn)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)


def test_single_transient_failure_does_not_break_circuit(monkeypatch):
    # 单次抖动：只降级当前词，后续候选词照常尝试（原行为）
    calls = []

    def flaky(query, limit=5):
        calls.append(query)
        if len(calls) == 1:
            raise TransientError("429")
        return {"status": 200, "error": None, "data": {"web": [{"url": "https://a.com/x"}]}}

    _fake(monkeypatch, flaky)
    state = _run_state()

    first = score.score_candidate({"text": "q1"}, state)
    second = score.score_candidate({"text": "q2"}, state)

    assert first["difficulty_label"] == "Estimated"
    assert state["firecrawl_degraded"] is False
    assert second["difficulty_label"] == "Measured"  # 第二个词仍真的去查了
    assert len(calls) == 2


def test_success_resets_transient_streak(monkeypatch):
    # 抖动夹在成功之间：连续计数被清零，永远不到阈值
    calls = []

    def alternating(query, limit=5):
        calls.append(query)
        if len(calls) % 2 == 1:
            raise TransientError("429")
        return {"status": 200, "error": None, "data": {"web": [{"url": "https://a.com/x"}]}}

    _fake(monkeypatch, alternating)
    state = _run_state()

    for i in range(score.TRANSIENT_STREAK_LIMIT * 2):
        score.score_candidate({"text": f"q{i}"}, state)
        assert state["firecrawl_degraded"] is False
        assert state["transient_streak"] <= 1


def test_consecutive_transient_failures_break_circuit(monkeypatch):
    # 持续限流：达到阈值即熔断，剩余候选词走 skipped_degraded 快路径不再发请求
    calls = []

    def always_429(query, limit=5):
        calls.append(query)
        raise TransientError("429")

    _fake(monkeypatch, always_429)
    state = _run_state()

    for i in range(score.TRANSIENT_STREAK_LIMIT):
        score.score_candidate({"text": f"q{i}"}, state)

    assert state["firecrawl_degraded"] is True
    assert state["degrade_reason"] == "transient_streak"

    before = len(calls)
    rest = score.score_candidate({"text": "q-after"}, state)
    assert len(calls) == before  # 熔断后不再发请求
    assert rest["signals"]["firecrawl"]["status"] == "skipped_degraded"
    assert rest["difficulty_label"] == "Estimated"


def test_quota_error_still_breaks_immediately(monkeypatch):
    # 401/402（额度耗尽）不受熔断阈值影响，第一次就整轮降级（原行为）
    from keyword_research.connectors._errors import QuotaExceededError

    def quota(query, limit=5):
        raise QuotaExceededError("402")

    _fake(monkeypatch, quota)
    state = _run_state()

    score.score_candidate({"text": "q"}, state)

    assert state["firecrawl_degraded"] is True
    assert state["degrade_reason"] == "quota_exceeded"
