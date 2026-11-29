"""connectors/_errors.py — 自研（不是 vendor），基于对 firecrawl.py 真实源码
的核实结果做错误分类（见本计划"关键实现事实"第 3 条）：

  - HTTP 401/402（"asked for auth/credits"）-> keyless 免费层用尽
    -> QuotaExceededError（不重试，本轮运行剩余候选词全部降级）
  - HTTP 429 / 5xx / 网络失败（status=0）-> TransientError（重试一次，
    仍失败则该候选词单独降级为 Estimated，不影响其余候选词）
"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace

from . import firecrawl


class QuotaExceededError(Exception):
    """免费额度/信用耗尽（HTTP 401/402）。"""


class TransientError(Exception):
    """限流/网络/服务端错误，可能重试后恢复。"""


def classify_firecrawl_result(result: dict) -> dict:
    status = result.get("status")
    if status in (401, 402):
        raise QuotaExceededError(
            f"firecrawl reported status={status} (keyless free tier exhausted)"
        )
    if result.get("error") and (
        status == 429 or status == 0 or (isinstance(status, int) and status >= 500)
    ):
        raise TransientError(
            f"firecrawl transient failure: status={status} error={result.get('error')}"
        )
    return result


def firecrawl_search(query: str, limit: int = 5, sleep_seconds: float = 1.5) -> dict:
    """调用 vendored connectors/firecrawl.py 的 search，瞬时错误重试一次。"""
    args = SimpleNamespace(
        command="search", query=query, limit=limit, scrape=False,
        country=None, tbs=None, include_domains=None, exclude_domains=None,
    )
    spec = firecrawl.build_spec(args)
    key = os.environ.get(firecrawl.ENV_KEY, "")

    attempt = 0
    while True:
        result = firecrawl.call(key, spec["request"])
        try:
            return classify_firecrawl_result(result)
        except TransientError:
            if attempt >= 1:
                raise
            attempt += 1
            time.sleep(sleep_seconds)
