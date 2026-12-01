"""pipeline/report.py — Phase Deliver: 写 {output_root}/{category}/{candidates.json,
clusters.md,competitor-signals.md}（spec Requirement 6：只写输出目录，绝不碰
任何项目的 src/content/）。

输出根默认是相对路径 output/（按运行时 CWD 解析）：装成命令后源码在
site-packages 里，不能把输出写进安装目录。测试 monkeypatch OUTPUT_ROOT 指向
tmp_path；CLI 用 --output-dir 覆盖。"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

OUTPUT_ROOT = Path("output")


def render_clusters_md(category: str, clusters: list[dict]) -> str:
    lines = [f"# {category} — Keyword Clusters", ""]
    for cluster in sorted(clusters, key=lambda c: -len(c["candidates"])):
        lines.append(f"## {cluster['cluster_label']} ({len(cluster['candidates'])} candidates)")
        lines.append("")
        for cand in cluster["candidates"]:
            tags = "/".join(cand.get("intent_tags", [])) or "untagged"
            geo = " · GEO-friendly" if cand.get("geo_friendly") else ""
            review_note = ""
            if cand.get("difficulty_label") in ("Estimated", "N/A"):
                review_note = " — _建议人工用 WebSearch/WebFetch 复核_"
            opp = _opportunity_fragment(cand)
            lines.append(
                f"- **{cand['text']}** — {tags}{geo} — difficulty: "
                f"{cand.get('difficulty_label', 'N/A')}{opp}{review_note}"
            )
        lines.append("")
    return "\n".join(lines)


def _opportunity_fragment(cand: dict) -> str:
    """机会分片段：Measured 输入才出数字，否则 NOT_SCORED（不伪装可比性）。"""
    opp = cand.get("opportunity")
    if opp is None:
        return ""
    if opp == "NOT_SCORED":
        return " — opportunity: NOT_SCORED"
    return f" — opportunity: {opp}"


def _serp_signal(cand: dict) -> dict:
    """读候选词的 SERP 竞品信号槽位。

    score 按运行时配置写入 signals["serper"]（有 SERPER_API_KEY）、
    signals["searxng"]（SEARXNG_URL 配置）或 signals["firecrawl"]
    （keyless 最后一级）——渲染层不关心本次用的哪个源，统一按这个回退序取。"""
    signals = cand.get("signals") or {}
    return (signals.get("serper") or signals.get("searxng")
            or signals.get("firecrawl") or {})


def render_competitor_signals_md(category: str, candidates: list[dict], category_context: dict) -> str:
    lines = [f"# {category} — Competitor & Attention Signals", ""]
    lines.append("## Category-level attention (Wikimedia Pageviews)")
    lines.append(f"- status: {category_context.get('status')}")
    if category_context.get("total_views") is not None:
        lines.append(f"- total views (recent window, proxy): {category_context['total_views']}")
    lines.append(f"- note: {category_context.get('note', '')}")
    lines.append("")
    lines.append("## Per-candidate competitor domains (SERP)")

    firecrawl_statuses = {
        _serp_signal(cand).get("status") for cand in candidates
    }
    if "ok" not in firecrawl_statuses and firecrawl_statuses & {"quota_exceeded", "skipped_degraded"}:
        lines.append(
            "_SERP search (Firecrawl/Serper/SearXNG) was unavailable for this entire run "
            "(quota exhausted) — no competitor domains were collected. "
            "All candidates in this run are labeled Estimated._"
        )
    elif "ok" not in firecrawl_statuses and firecrawl_statuses & {"transient_failure_after_retry"}:
        lines.append(
            "_SERP search (Firecrawl/Serper/SearXNG) failed for every candidate in this run "
            "(transient errors after retry) — no competitor domains were "
            "collected._"
        )
    elif _soft_rate_limited(candidates):
        # 软限流：status 全是 ok（上面两个分支都以 "ok" not in 为前提，接不住
        # 这种情况），但 ok 全是 0 域名 + 后半程 skipped_degraded——请求发出去
        # 了、credits 扣了、数据零产出。不注明的话读者只看到空列表，不知道是
        # 被限流还是这些词真没竞品。
        lines.append(
            "_SERP search returned HTTP 200 with empty result sets for every "
            "attempted candidate (soft rate limiting — credits were consumed "
            "but no data came back), then the run circuit-broke. No competitor "
            "domains were collected; all candidates are labeled Estimated._"
        )

    for cand in candidates:
        domains = _serp_signal(cand).get("competitor_domains", [])
        if domains:
            lines.append(f"- **{cand['text']}**: {', '.join(domains)}")
    return "\n".join(lines)


def _soft_rate_limited(candidates: list[dict]) -> bool:
    """软限流判定：尝试过的词全是「ok 但 0 域名」，且存在熔断后的 skipped。

    三个条件缺一不可——只有 ok+0 域名而没有 skipped，可能是这批词真没竞品
    （正常的空结果，不该报限流）；有 skipped 但 ok 里混着有域名的，说明拿到过
    数据，也不是整轮限流。"""
    attempted = [
        _serp_signal(c)
        for c in candidates
        if _serp_signal(c).get("status") == "ok"
    ]
    if not attempted:
        return False
    has_skipped = any(
        _serp_signal(c).get("status") == "skipped_degraded"
        for c in candidates
    )
    return has_skipped and all(s.get("competitor_domain_count") == 0 for s in attempted)


def write_report(
    category: str,
    candidates: list[dict],
    clusters: list[dict],
    category_context: dict,
    snapshot: bool = True,
    output_root: Path = OUTPUT_ROOT,
    gap_stats: dict | None = None,
) -> None:
    """gap_stats 由 pipeline.gap.analyze 返回；active=True 时额外写 gap.md
    （选题排期报告）。

    顶层四文件永远是最新一轮的镜像（路径不变，读者零改动）；每轮归档一份
    完整副本到 history/<date>_<HHMMSS>/（时间戳解决同日多次运行互相覆盖），
    snapshot=False 可关。本轮没产出的文件（如 gap 未激活时的 gap.md）会从
    顶层删掉，不留上一轮的过期残留。"""
    category_dir = output_root / category
    category_dir.mkdir(parents=True, exist_ok=True)

    files = {
        "candidates.json": json.dumps(candidates, indent=2, ensure_ascii=False),
        "clusters.md": render_clusters_md(category, clusters),
        "competitor-signals.md": render_competitor_signals_md(
            category, candidates, category_context
        ),
    }
    if gap_stats and gap_stats.get("active"):
        from . import gap  # 局部 import 避免 report↔gap 无谓的模块级耦合
        files["gap.md"] = gap.render_gap_md(category, candidates, gap_stats)

    for name, content in files.items():
        (category_dir / name).write_text(content, encoding="utf-8")
    stale_gap = category_dir / "gap.md"
    if "gap.md" not in files and stale_gap.exists():
        stale_gap.unlink()

    if snapshot:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        snap_dir = category_dir / "history" / stamp
        snap_dir.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (snap_dir / name).write_text(content, encoding="utf-8")
