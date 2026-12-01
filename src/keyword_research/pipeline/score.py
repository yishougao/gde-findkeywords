# scripts/keyword-research/pipeline/score.py
"""pipeline/score.py — Phase Score + GEO-Check: 信号聚合 + Measured/
Estimated 标注（spec Requirement 2）+ 优雅降级（spec Requirement 5）。

pageviews 信号按品类整体调用一次而不是逐条候选词调用——见本计划"关键实现事
实"第 5 条：pageviews.py 需要精确的 Wikipedia 条目标题，本模块未 vendor 负责
名称解析的 kg.py，逐条候选词调用绝大多数会 404，只会浪费额度配额。
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from ..connectors import openpagerank, pageviews, serper, serp_searxng, wiki_search
from ..connectors._errors import QuotaExceededError, TransientError, firecrawl_search
from . import usage_ledger
from .textnorm import tokenize

# 额度台账写运行目录（CWD）而不是源码目录：装成命令后源码在 site-packages 里，
# 不可写也不该写。测试 monkeypatch 本属性指向 tmp_path。
LEDGER_PATH = Path(".usage-ledger.json")


def extract_competitor_domains(firecrawl_result: dict | None, limit: int = 5) -> list[str]:
    """防御式解析 Firecrawl /search 响应里的竞品域名。

    响应信封的确切结构在撰写本函数时未经真实网络调用验证（见本计划"关键实现
    事实"第 7 条）——依次尝试几种可能的 key 路径，解析不出就返回空列表而不是
    抛异常，让这一个信号缺失而不是让整条流水线崩溃。如果 Task 1.6/11.1 的真实
    调用发现了另一种信封结构，在这里补充对应的 key 路径。
    """
    data = (firecrawl_result or {}).get("data") or {}
    items = []
    if isinstance(data, dict):
        for key in ("web", "data", "results"):
            value = data.get(key)
            if isinstance(value, list):
                items = value
                break
    elif isinstance(data, list):
        items = data

    domains: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or item.get("link")
        if not isinstance(url, str) or not url:
            continue
        host = urlsplit(url).netloc.lower()
        if host and host not in seen:
            seen.add(host)
            domains.append(host)
        if len(domains) >= limit:
            break
    return domains


# 连续瞬时失败熔断阈值。实测背景：Firecrawl keyless 层限流（HTTP 429）时会带
# Retry-After: 30，_http 内部退避后 _errors 再重试一次，单个候选词要 ~125s——
# 若把 429 一律当"只影响单个词的瞬时错误"，85 词的整轮要跑 3 小时。单次抖动
# 仍然只降级当前词（计数不达阈值就不熔断，原行为不变）；连续 3 次失败说明是
# 持续限流而不是抖动，熔断整轮走 skipped_degraded 快路径。
TRANSIENT_STREAK_LIMIT = 3

# 连续「HTTP 200 但 0 竞品域名」的熔断阈值（软限流）。与上面是两回事：
# 硬限流（429）会抛 TransientError，接得住；软限流不报错、status 仍是 ok，
# 只是响应里没有数据——实测一次全量跑 200 条全空，credits 照扣、数据零产出，
# 且没有任何异常冒出来，不单独设熔断就会静默烧光额度。
# 取 3 的依据：Firecrawl search 对正常查询总会返回 Google 结果，0 域名不是
# 「这个词查不到」而是「被限流了」；连续 3 次足以区分偶发空与持续空。
# 已知取舍：若上游改了响应结构导致解析失败（extract_competitor_domains 返回
# []），会被误判为软限流而提前熔断——但那种情况下本来也拿不到数据，提前停
# 止烧 credits 优于跑完全程一无所获。
EMPTY_STREAK_LIMIT = 3


def _serp_source(run_state: dict) -> str:
    """当前 SERP 源：serper（有 key）→ searxng（免费自托管，配置了就进链）
    → firecrawl（keyless 最后一级）。

    源切换（Serper 额度耗尽 / SearXNG 实例不可达）后以 run_state["serp_source"]
    为准；未切换过则按运行配置推导——直接构造 run_state 的测试不写该字段也能用。"""
    if run_state.get("serp_source"):
        return run_state["serp_source"]
    if run_state.get("serper_key"):
        return "serper"
    if run_state.get("searxng"):
        return "searxng"
    return "firecrawl"


def score_candidate(candidate: dict, run_state: dict) -> dict:
    """`run_state` 在整个运行期间跨候选词共享：
    {"firecrawl_degraded": bool, "serper_key": str | None, "searxng": bool,
     "openpagerank_key": str | None, "transient_streak": int,
     "empty_streak": int, "degrade_reason": str | None}

    SERP 源选择（见 _serp_source）：Serper key → SearXNG → Firecrawl。两条路径
    抛同款异常（QuotaExceeded/Transient）、写同一个信号槽位语义
    （signals["serper"/"searxng"/"firecrawl"]，下游读取用 report._serp_signal
    的回退序），熔断与降级逻辑共用。降级级联：Serper 额度耗尽且配置了
    SearXNG → 切 SearXNG 打余下的词（不熔断整轮）；SearXNG 实例不可达/持续
    空响应 → 切 Firecrawl；Firecrawl 是最后一级，失败才熔断整轮。
    """
    signals: dict = {}
    signal_key = _serp_source(run_state)

    if run_state["firecrawl_degraded"]:
        signals[signal_key] = {"status": "skipped_degraded"}
        candidate["difficulty_label"] = "Estimated"
        candidate["signals"] = signals
        return candidate

    try:
        if signal_key == "serper":
            result = serper.search(candidate["text"], run_state["serper_key"])
            # Serper 的 organic 是平铺列表（url 键已归一），借 extract 的
            # data-as-list 分支解析，不另写一套域名提取。
            domains = extract_competitor_domains(
                {"data": result.get("organic") or []}
            )
            source = "serper.dev Google SERP"
        elif signal_key == "searxng":
            # search() 不抛网络异常（状态写在返回值里），失败在这里切源：
            # 实例没配/不可达 → 余下的词走 Firecrawl，当前词如实标失败。
            result = serp_searxng.search(candidate["text"])
            if result.get("configured") is False or result.get("status") != 200:
                run_state["serp_source"] = "firecrawl"
                run_state["transient_streak"] = 0
                signals[signal_key] = {
                    "status": "transient_failure_after_retry",
                    "source": "self-hosted SearXNG",
                    "error": result.get("error"),
                }
                candidate["difficulty_label"] = "Estimated"
                candidate["signals"] = signals
                return candidate
            domains = extract_competitor_domains(
                {"data": result.get("results") or []}
            )
            source = "self-hosted SearXNG"
        else:
            result = firecrawl_search(candidate["text"], limit=5)
            domains = extract_competitor_domains(result)
            source = "firecrawl.dev SERP search"
        run_state["transient_streak"] = 0
        # 缓存命中不消耗上游额度，不入账——否则 TTL 内重跑会虚增调用数，
        # 额度台账失真（serper 走 _cache，firecrawl 响应无 from_cache 字段）。
        if not result.get("from_cache") and usage_ledger.record_call(
            LEDGER_PATH, signal_key
        ):
            run_state.setdefault("quota_warnings", set()).add(signal_key)
        signals[signal_key] = {
            "status": "ok",
            "source": source,
            "competitor_domain_count": len(domains),
            "competitor_domains": domains,
        }
        # HTTP 200 但结果集为空是真实观测到的软限流现象——"我们问了但没问到
        # 结果"跟"我们根本问不了"是两回事（status 仍是 ok），但对人工审核来说
        # 跟"没查到"一样不可信，不能标 Measured（spec Requirement 2）。
        difficulty_label = "Measured" if domains else "Estimated"

        # 软限流熔断：拿到真数据就清零，连续空说明是持续限流而非个别词冷门
        if domains:
            run_state["empty_streak"] = 0
        else:
            run_state["empty_streak"] = run_state.get("empty_streak", 0) + 1
            if run_state["empty_streak"] >= EMPTY_STREAK_LIMIT:
                if signal_key == "searxng":
                    # 自托管实例持续 200-空（多半是引擎被墙/配置坏）→ 切
                    # Firecrawl 打余下的词，不熔断整轮（Firecrawl 还能用）
                    run_state["serp_source"] = "firecrawl"
                    run_state["empty_streak"] = 0
                else:
                    run_state["firecrawl_degraded"] = True
                    run_state["degrade_reason"] = "empty_streak"

        if domains and run_state["openpagerank_key"]:
            opr = openpagerank.query(domains, run_state["openpagerank_key"])
            if usage_ledger.record_call(LEDGER_PATH, "openpagerank"):
                run_state.setdefault("quota_warnings", set()).add("openpagerank")
            signals["openpagerank"] = {
                "status": "ok" if not opr.get("error") else opr["error"],
                "source": "Open PageRank",
                "results": opr.get("results", []),
            }
    except QuotaExceededError:
        if signal_key == "serper" and run_state.get("searxng"):
            # Serper 免费 2500 次用尽 → 免费无限的 SearXNG 接手余下候选词。
            # 当词已查失败，如实标 quota_exceeded → Estimated（不重试，
            # 避免 except 分支里的重入把信号槽位写乱）。
            run_state["serp_source"] = "searxng"
        else:
            run_state["firecrawl_degraded"] = True
            run_state["degrade_reason"] = "quota_exceeded"
        signals[signal_key] = {"status": "quota_exceeded"}
        difficulty_label = "Estimated"
    except TransientError:
        run_state["transient_streak"] = run_state.get("transient_streak", 0) + 1
        if run_state["transient_streak"] >= TRANSIENT_STREAK_LIMIT:
            # 持续限流而非抖动：熔断整轮，避免逐词付 ~125s 的退避代价
            run_state["firecrawl_degraded"] = True
            run_state["degrade_reason"] = "transient_streak"
        signals[signal_key] = {"status": "transient_failure_after_retry"}
        difficulty_label = "Estimated"

    candidate["signals"] = signals
    candidate["difficulty_label"] = difficulty_label
    return candidate


def _title_relevant(label: str, title: str | None) -> bool:
    """解析出的标题必须覆盖标签的多数内容词，才算真解析成功。

    MediaWiki search 是模糊相关排序，不是精确匹配——实测 "Wooden watch box"
    的首条是 "Red box"（只共享 box），"background removal" 的首条是
    "Photopea"（零共享）。这类结果的浏览量与我们的品类毫无关系，采纳它等于
    用无关数据冒充品类关注度。阈值 0.5：共享词过半才认，宁可回退 label 猜测
    （猜测至少在字面上就是这个标签）。"""
    if not title:
        return False
    label_tokens = tokenize(label)
    if not label_tokens:
        return False
    title_tokens = tokenize(title)
    overlap = len(label_tokens & title_tokens) / len(label_tokens)
    return overlap >= 0.5


def score_category_context(category_label_text: str, run_state: dict) -> dict:
    """品类级（不是逐候选词）Wikipedia 关注度信号，写入 competitor-signals.md
    作为背景上下文。

    标题解析：先用 wiki_search 把品类标签解析成真实条目标题，但**必须过相关性
    闸门**——MediaWiki search 返回的是模糊相关结果而非精确匹配（实测
    "Wooden watch box" 的首条是 "Red box"、"background removal" 是 "Photopea"），
    盲取首条会拿一个无关条目的浏览量当品类关注度，还标成 mediawiki_search，
    比 label 猜测更误导。闸门不过就回退原 capitalize 猜测并如实标注。"""
    label = category_label_text.strip()
    guessed = label.capitalize().replace(" ", "_")
    resolved = wiki_search.resolve_title(label)
    article = resolved if _title_relevant(label, resolved) else None
    article = article or guessed
    # 只有过了闸门才认 mediawiki_search；回退猜测时如实标注，不冒充已解析
    title_source = "mediawiki_search" if article != guessed else "label_guess"

    start, end = pageviews.default_range("monthly", months=12)
    result = pageviews.series(article, start=start, end=end)
    if usage_ledger.record_call(LEDGER_PATH, "pageviews"):
        run_state.setdefault("quota_warnings", set()).add("pageviews")
    if result.get("error"):
        return {
            "status": "not_found",
            "article_tried": article,
            "title_source": title_source,
            "source": "Wikimedia Pageviews",
            "note": "no matching Wikipedia article for this category label",
        }
    if title_source == "label_guess":
        note = (
            "Measured via Wikimedia Pageviews API, but the article title was "
            "guessed from the category label (name resolution returned nothing) "
            "— treat as directional, not exact."
        )
    else:
        note = (
            "Measured via Wikimedia Pageviews API; title resolved from the "
            "category label via MediaWiki search. Wikipedia attention is a "
            "proxy for topic demand, not search volume."
        )
    return {
        "status": "ok",
        "source": "Wikimedia Pageviews",
        "article": article,
        "title_source": title_source,
        "total_views": result["total"],
        "note": note,
    }
