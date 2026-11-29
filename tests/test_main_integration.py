import json

from keyword_research import cli as main_module
from keyword_research.pipeline import seed, score


def test_run_end_to_end_with_mocked_network(tmp_path, monkeypatch):
    # 网络层全部 mock：suggest 返回空扩展、firecrawl 立即报额度耗尽（练到降级路径）、
    # pageviews 返回未找到条目——三条都不需要真实网络。
    monkeypatch.setattr(main_module, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(
        main_module.suggest, "suggest", lambda query, **k: {"suggestions": []}
    )

    from keyword_research.connectors._errors import QuotaExceededError

    def fake_firecrawl_search(query, limit=5):
        raise QuotaExceededError("simulated quota exhaustion")

    monkeypatch.setattr(score, "firecrawl_search", fake_firecrawl_search)
    monkeypatch.setattr(
        score.pageviews, "series", lambda article, **k: {"total": 0, "error": "no data"}
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)
    monkeypatch.setattr(main_module.report, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")

    exit_code = main_module.run("zhihewood", "wooden-watch-box")

    assert exit_code == 0
    category_dir = tmp_path / "wooden-watch-box"
    candidates = json.loads((category_dir / "candidates.json").read_text(encoding="utf-8"))
    assert len(candidates) == 90  # 与 Task 3 的真实数据统计一致
    assert all(c["difficulty_label"] == "Estimated" for c in candidates)  # 全程降级
    assert (category_dir / "clusters.md").exists()
    assert (category_dir / "competitor-signals.md").exists()


def test_run_prints_quota_warning_when_usage_ledger_crosses_threshold(tmp_path, monkeypatch, capsys):
    # usage_ledger.record_call 计算出的"过 80% 免费额度"信号必须真的传到用户
    # 眼前（tasks.md 3.5）——之前 score.py 算完就扔，main.py 也从没 import 过
    # usage_ledger，这个警告永远不会被打印出来。
    monkeypatch.setattr(main_module, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(
        main_module.suggest, "suggest", lambda query, **k: {"suggestions": []}
    )

    def fake_firecrawl_search(query, limit=5):
        return {"status": 200, "error": None, "data": {"web": [{"url": "https://a.com/x"}]}}

    monkeypatch.setattr(score, "firecrawl_search", fake_firecrawl_search)
    monkeypatch.setattr(
        score.pageviews, "series", lambda article, **k: {"total": 0, "error": "no data"}
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: True)
    monkeypatch.setattr(main_module.report, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")

    exit_code = main_module.run("zhihewood", "wooden-watch-box")

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "firecrawl" in captured.err
    assert "80%" in captured.err


def test_run_missing_category_returns_nonzero_without_writing_output(tmp_path, monkeypatch):
    monkeypatch.setattr(main_module.report, "OUTPUT_ROOT", tmp_path)
    exit_code = main_module.run("zhihewood", "category-that-does-not-exist")
    assert exit_code == 1
    assert not (tmp_path / "category-that-does-not-exist").exists()
