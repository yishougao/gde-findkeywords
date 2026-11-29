"""软限流熔断：HTTP 200 + 0 域名连续出现时停手，不再白烧 credits。

与 429 熔断（test_score_circuit_breaker.py）是两套判据：那边接异常，这边
status 全是 ok、一个异常都没有——不单独设熔断就会静默烧光额度。"""
from keyword_research.pipeline import report, score


def _run_state():
    return {"firecrawl_degraded": False, "openpagerank_key": None,
            "transient_streak": 0, "empty_streak": 0, "degrade_reason": None}


def _ok(domains):
    def fake(query, limit=5):
        return {"status": 200, "error": None,
                "data": {"web": [{"url": f"https://{d}/x"} for d in domains]}}
    return fake


def _fake_network(monkeypatch, fn):
    monkeypatch.setattr(score, "firecrawl_search", fn)
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)


def test_consecutive_empty_responses_break_circuit(monkeypatch):
    # 全空：第 EMPTY_STREAK_LIMIT 条触发熔断，后续不再发请求
    calls = []

    def always_empty(query, limit=5):
        calls.append(query)
        return {"status": 200, "error": None, "data": {"web": []}}

    _fake_network(monkeypatch, always_empty)
    state = _run_state()

    for i in range(score.EMPTY_STREAK_LIMIT):
        score.score_candidate({"text": f"q{i}"}, state)

    assert state["firecrawl_degraded"] is True
    assert state["degrade_reason"] == "empty_streak"

    before = len(calls)
    rest = score.score_candidate({"text": "after"}, state)
    assert len(calls) == before  # 熔断后不再扣 credits
    assert rest["signals"]["firecrawl"]["status"] == "skipped_degraded"


def test_getting_data_resets_empty_streak(monkeypatch):
    # 空-空-有数据循环：拿到真数据就清零，streak 永远爬不到阈值 3
    calls = []

    def alternating(query, limit=5):
        calls.append(query)
        if len(calls) % 3 == 0:
            return {"status": 200, "error": None,
                    "data": {"web": [{"url": "https://real.com/x"}]}}
        return {"status": 200, "error": None, "data": {"web": []}}

    _fake_network(monkeypatch, alternating)
    state = _run_state()

    for i in range(score.EMPTY_STREAK_LIMIT * 3):
        score.score_candidate({"text": f"q{i}"}, state)
        assert state["firecrawl_degraded"] is False
        # 模式是空-空-数据，故峰值连续 2 次；数据一到即归零，爬不到 3
        assert state["empty_streak"] <= 2


def test_single_empty_response_does_not_break(monkeypatch):
    # 偶发单次空（某个词真没竞品）不触发——阈值是连续 3 次
    calls = []

    def mostly_ok(query, limit=5):
        calls.append(query)
        if len(calls) == 1:
            return {"status": 200, "error": None, "data": {"web": []}}
        return {"status": 200, "error": None,
                "data": {"web": [{"url": "https://a.com/x"}]}}

    _fake_network(monkeypatch, mostly_ok)
    state = _run_state()

    first = score.score_candidate({"text": "q1"}, state)
    second = score.score_candidate({"text": "q2"}, state)

    assert first["difficulty_label"] == "Estimated"  # 单次空如实降级
    assert state["firecrawl_degraded"] is False
    assert second["difficulty_label"] == "Measured"  # 后续照常尝试


def test_empty_and_transient_streaks_are_independent(monkeypatch):
    # 两种熔断各管各的计数：transient 抛异常时不碰 empty_streak
    from keyword_research.connectors._errors import TransientError

    state = _run_state()
    _fake_network(monkeypatch, _ok(["a.com"]))
    score.score_candidate({"text": "has-data"}, state)
    assert state["empty_streak"] == 0

    def raise_transient(query, limit=5):
        raise TransientError("429")

    monkeypatch.setattr(score, "firecrawl_search", raise_transient)
    score.score_candidate({"text": "boom"}, state)
    # 异常路径只累加 transient_streak，empty_streak 保持原值
    assert state["transient_streak"] == 1
    assert state["empty_streak"] == 0


def test_report_notes_soft_rate_limit_when_all_empty_then_skipped():
    # 软限流：status 全 ok 但 0 域名 + 后半程 skipped → 必须出说明
    candidates = [
        {"text": "a", "signals": {"firecrawl": {
            "status": "ok", "competitor_domain_count": 0,
            "competitor_domains": []}}},
        {"text": "b", "signals": {"firecrawl": {
            "status": "ok", "competitor_domain_count": 0,
            "competitor_domains": []}}},
        {"text": "c", "signals": {"firecrawl": {"status": "skipped_degraded"}}},
    ]
    out = report.render_competitor_signals_md("cat", candidates, {"status": "not_found"})
    assert "soft rate limiting" in out


def test_report_stays_silent_on_normal_empty_results():
    # 只有 ok+0 域名、没有 skipped：可能是这批词真没竞品，不该报限流
    candidates = [
        {"text": "a", "signals": {"firecrawl": {
            "status": "ok", "competitor_domain_count": 0,
            "competitor_domains": []}}},
    ]
    out = report.render_competitor_signals_md("cat", candidates, {"status": "not_found"})
    assert "soft rate limiting" not in out


def test_report_stays_silent_when_some_data_came_back():
    # 混合（有词拿到了域名）说明没被整轮限流，也不该报
    candidates = [
        {"text": "a", "signals": {"firecrawl": {
            "status": "ok", "competitor_domain_count": 0,
            "competitor_domains": []}}},
        {"text": "b", "signals": {"firecrawl": {
            "status": "ok", "competitor_domain_count": 2,
            "competitor_domains": ["x.com", "y.com"]}}},
        {"text": "c", "signals": {"firecrawl": {"status": "skipped_degraded"}}},
    ]
    out = report.render_competitor_signals_md("cat", candidates, {"status": "not_found"})
    assert "soft rate limiting" not in out
    assert "x.com" in out  # 正常的域名列表照常渲染
