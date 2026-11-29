import json
import datetime as dt
from pathlib import Path

from keyword_research.pipeline import usage_ledger


def test_record_call_creates_and_increments(tmp_path):
    path = tmp_path / ".usage-ledger.json"
    usage_ledger.record_call(path, "openpagerank")
    usage_ledger.record_call(path, "openpagerank")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["openpagerank"]["calls"] == 2
    assert data["openpagerank"]["month"] == dt.date.today().strftime("%Y-%m")


def test_record_call_resets_on_month_change(tmp_path, monkeypatch):
    path = tmp_path / ".usage-ledger.json"
    path.write_text(
        json.dumps({"firecrawl": {"month": "2000-01", "calls": 999, "known_free_limit": 1000}}),
        encoding="utf-8",
    )
    usage_ledger.record_call(path, "firecrawl")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["firecrawl"]["calls"] == 1
    assert data["firecrawl"]["month"] == dt.date.today().strftime("%Y-%m")


def test_record_call_returns_true_past_80_percent_threshold(tmp_path):
    path = tmp_path / ".usage-ledger.json"
    month = dt.date.today().strftime("%Y-%m")
    path.write_text(
        json.dumps({"firecrawl": {"month": month, "calls": 799, "known_free_limit": 1000}}),
        encoding="utf-8",
    )
    warned = usage_ledger.record_call(path, "firecrawl")
    assert warned is True  # 800/1000 = 80%


def test_record_call_returns_false_when_no_known_limit(tmp_path):
    path = tmp_path / ".usage-ledger.json"
    warned = usage_ledger.record_call(path, "suggest")
    assert warned is False


def test_record_call_survives_write_failure_without_raising(tmp_path, monkeypatch):
    # 只读目录/磁盘满等情况下 write_text 会抛 OSError——这是一个记账副作用，
    # 不该让调用方（score_candidate 的 try 块，且这个异常类型不属于它已经
    # 处理的 QuotaExceededError/TransientError）连带崩溃，丢掉整轮已完成的
    # 打分结果（spec Requirement 5：优雅降级）。
    path = tmp_path / ".usage-ledger.json"

    def raising_write_text(self, *args, **kwargs):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(Path, "write_text", raising_write_text)

    warned = usage_ledger.record_call(path, "firecrawl")
    assert warned is False
