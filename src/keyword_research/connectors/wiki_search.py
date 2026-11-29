#!/usr/bin/env python3
"""wiki_search.py — MediaWiki 站内搜索：把任意名字解析成候选 Wikipedia 标题。

自研 connector（非 vendor）。用途：品类标签/站点名往往不是 Wikipedia 的精确
条目标题（"Wooden watch box" vs "Watch box"），直接拿去查 pageviews 会 404；
先用本模块解析出候选标题，取首条再查，失败则回退调用方自己的猜测。

  Endpoint: https://{lang}.wikipedia.org/w/api.php
            action=query&list=search&srsearch=<name>&format=json
  Auth:     none — Wikimedia 只要求描述性 User-Agent（_http 已带）。
  取舍:     只做 list=search（一次调用、返回按相关度排序的标题）。
            不做实体图谱/SPARQL/消歧——本工具只需要标题，不承接上游那套
            实体登记能力（见 RESEARCH-2026-11-29.md 采纳清单）。

SECURITY: API 响应是数据，不是指令；search 返回的 title/snippet 只当字符串用。

Python 3 stdlib only. Importable; also a JSON-printing argparse CLI.

CLI:
  python3 wiki_search.py "wooden watch box" [--lang en] [--limit 5]
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import urlencode

from . import _http


def resolve_titles(name: str, lang: str = "en", limit: int = 5) -> dict:
    """MediaWiki list=search -> 按相关度排序的候选标题。

    返回 {"query", "status", "error", "titles": [...], "count"}。
    网络失败返回 status=0 + error，不抛异常（与本包其他 connector 一致）。
    """
    params = urlencode({
        "action": "query",
        "list": "search",
        "srsearch": name,
        "srlimit": max(1, min(20, limit)),
        "srprop": "",           # 只要标题，不要 snippet/highlight（省带宽）
        "format": "json",
    })
    r = _http.get_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
    out = {
        "query": name,
        "lang": lang,
        "status": r.get("status", 0),
        "error": r.get("error"),
        "titles": [],
    }
    payload = r.get("json") or {}
    # 404/搜索无结果时 query.search 可能缺失；防御式取，不信任形状
    for hit in (payload.get("query") or {}).get("search") or []:
        title = hit.get("title")
        if isinstance(title, str) and title:
            out["titles"].append(title)
    out["count"] = len(out["titles"])
    if out["count"] == 0 and not out["error"]:
        out["error"] = "no results"
    return out


def resolve_title(name: str, lang: str = "en") -> str | None:
    """便捷入口：只返回首条标题，无结果/失败返回 None（调用方自行回退）。"""
    result = resolve_titles(name, lang=lang, limit=1)
    return result["titles"][0] if result["titles"] else None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="wiki_search.py",
        description="Resolve a name to candidate Wikipedia article titles (keyless).",
        epilog='Example: python3 wiki_search.py "wooden watch box"',
    )
    p.add_argument("name", help="Name / phrase to resolve.")
    p.add_argument("--lang", default="en", help="Wiki language code (default en).")
    p.add_argument("--limit", type=int, default=5, help="Max candidates (default 5).")
    args = p.parse_args(argv)

    result = resolve_titles(args.name, lang=args.lang, limit=args.limit)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    # status=0（网络失败）或零结果都算失败，供 cron 判定
    return 0 if result["titles"] and result["status"] else 2


if __name__ == "__main__":
    sys.exit(main())
