"""pipeline/usage_ledger.py — 本地额度使用记录（design doc §本地额度使用记录）。

写 scripts/keyword-research/.usage-ledger.json（gitignored）。当某个 connector
本月调用次数接近已知免费额度的 80% 时返回 True，由调用方（main.py）在运行结束
时打印提示——不阻断运行。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

KNOWN_FREE_LIMITS = {
    "firecrawl": 1000,   # ~1,000 free credits/month（firecrawl.py module docstring）
    "openpagerank": None,
    "suggest": None,
    "pageviews": None,
    "searxng": None,     # 自托管无限额（自己的 VPS），记账只为用量可视
}
WARNING_THRESHOLD = 0.8


def _current_month() -> str:
    return dt.date.today().strftime("%Y-%m")


def load_ledger(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def record_call(path: Path, connector_name: str) -> bool:
    ledger = load_ledger(path)
    month = _current_month()
    entry = ledger.get(connector_name, {})
    if entry.get("month") != month:
        entry = {"month": month, "calls": 0}
    entry["calls"] = entry.get("calls", 0) + 1

    limit = KNOWN_FREE_LIMITS.get(connector_name)
    if limit is not None:
        entry["known_free_limit"] = limit
    ledger[connector_name] = entry
    try:
        path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        # 记账副作用不该让调用方（score_candidate 的 try 块）连带崩溃——只读
        # 目录/磁盘满时放弃这次记账，不触发额度警告，不阻断打分流程
        # （spec Requirement 5：优雅降级）。
        return False

    known_limit = entry.get("known_free_limit")
    if known_limit is not None:
        return entry["calls"] >= WARNING_THRESHOLD * known_limit
    return False
