"""keyword_research.cli — 命令行入口（console script: keyword-research）。

Headless 约定（服务器/cron 场景）：
  - 进度与警告一律走 stderr；stdout 只在 --json 时输出一份机器可读摘要。
  - 不交互：没有任何 prompt，参数缺错直接非零退出。
  - 退出码：0 成功；1 种子数据缺失（SeedDataMissingError）；2 参数错误。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .connectors import serp_searxng, suggest
from .pipeline import classify, cluster, gap, opportunity, report, score, seed, site_seeds

CALL_SLEEP_SECONDS = 1.5

SEED_SOURCES = ("product-specs", "site-pages")
# profile 缺省跟随种子源：product-specs 配 b2b 采购信号，site-pages 配
# consumer 工具站信号（可 --profile 显式覆盖）。
DEFAULT_PROFILE = {"product-specs": "b2b", "site-pages": "consumer"}


def load_env_file(path: Path) -> None:
    """把 KEY=VALUE 行注入 os.environ（已存在的 env 优先，不覆盖）。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if key and key not in os.environ:
            os.environ[key] = value


def load_seeds(
    seed_source: str,
    shop: str,
    category: str,
    site_root: Path | None = None,
) -> tuple[str, list[dict]]:
    """按适配器取 (label, base_candidates)；数据缺失抛各自的
    SeedDataMissingError / SiteSeedsMissingError，由 run() 统一转退出码 1。"""
    if seed_source == "site-pages":
        root = site_root if site_root is not None else Path.cwd()
        return site_seeds.load_seeds(root, category)
    records = seed.load_category_records(shop, category)
    label = seed.category_label(records)
    candidates = seed.generate_seed_candidates(label, seed.aggregate_dimensions(records))
    print(f"[seed] {len(records)} records loaded for {category}", file=sys.stderr)
    return label, candidates


def run(
    shop: str,
    category: str,
    snapshot: bool = True,
    output_root: Path | None = None,
    sleep_seconds: float | None = None,
    seed_source: str = "product-specs",
    site_root: Path | None = None,
    profile: str | None = None,
    alphabet_soup: bool = False,
    intent_templates: tuple[str, ...] = (),
    ignore_covered: bool = False,
    site_mode: str | None = None,
) -> int:
    """对一个品类跑完整流水线。返回进程退出码（见模块 docstring）。

    output_root 为 None 时用 report.OUTPUT_ROOT（测试 monkeypatch 该属性）。
    sleep_seconds 为 None 时运行时读模块全局 CALL_SLEEP_SECONDS——不能做成
    默认参数值，def 时绑定会让测试的 monkeypatch 失效。
    alphabet_soup / intent_templates 为可选扩词变体（默认关，见 seed 模块
    常量 VARIANT_TOP_N / INTENT_TEMPLATES）。
    site_mode 为 None 时按 profile 推导（consumer→affiliate、b2b→b2b）。
    """
    if sleep_seconds is None:
        sleep_seconds = CALL_SLEEP_SECONDS
    try:
        label, candidates = load_seeds(seed_source, shop, category, site_root)
    except seed.SeedDataMissingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except site_seeds.SiteSeedsMissingError as exc:
        # 站点种子一个都没有、但 seeds.yaml 配了人工种子：允许纯人工种子起步
        # （整站重写场景——文章不再做候选后，无工具页的站点可能只剩人工种子）。
        manual = seed.load_manual_seeds(category)
        if seed_source != "site-pages" or not manual:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        label, candidates = category, []
        print(
            f"[seed] no site seeds; starting from {len(manual)} manual "
            "seeds (seeds.yaml)",
            file=sys.stderr,
        )

    print(f"[seed] {len(candidates)} base candidates generated", file=sys.stderr)

    # 人工扩词种子（seeds.yaml）：并入候选池（同词以手动身份为准），同时是
    # 扩词查询的唯一来源——未配置的品类一个查询都不发（见 seed.load_manual_seeds）。
    candidates = seed.add_manual_seeds(candidates, category)

    def suggest_fn(query: str):
        time.sleep(sleep_seconds)
        return suggest.suggest(query)

    # 变体查询成批发出时加随机休眠（0.3~1.0s）防风控；仅变体开启时生效，
    # 默认路径完全保持旧节奏。
    sleep_range = seed.VARIANT_SLEEP_RANGE if (alphabet_soup or intent_templates) else None
    candidates = seed.expand_with_suggestions(
        candidates, suggest_fn=suggest_fn,
        alphabet_soup=alphabet_soup, intent_templates=intent_templates,
        sleep_range=sleep_range,
    )
    print(f"[seed] {len(candidates)} candidates after autocomplete expansion", file=sys.stderr)

    # 黑名单上游过滤：扩词后、打分前剔除——被拉黑的词不烧 SERP 额度、
    # 不进 clusters/competitor-signals/candidates，名单留 gap.md 文末。
    blacklist = gap.load_blacklist(Path.cwd() / "blacklist.txt")
    candidates, blacklisted_removed = gap.split_blacklist(candidates, blacklist)
    if blacklisted_removed:
        print(
            f"[blacklist] {len(blacklisted_removed)} noise words removed "
            "before scoring (blacklist.txt)",
            file=sys.stderr,
        )

    if profile is None:
        profile = DEFAULT_PROFILE[seed_source]
    if site_mode is None:
        site_mode = classify.SITE_MODE_FOR.get(profile, "affiliate")
    candidates = [
        classify.classify_candidate(c, profile=profile, site_mode=site_mode)
        for c in candidates
    ]

    run_state = {
        "firecrawl_degraded": False,
        # Serper 优先（付费，.env 配置），未配置时按 searxng → firecrawl 回退
        "serper_key": os.environ.get("SERPER_API_KEY") or None,
        # 免费自托管回退链：SEARXNG_URL 配置了就进链（Serper 额度耗尽后接手）
        "searxng": serp_searxng.is_configured(),
        "openpagerank_key": os.environ.get("OPENPAGERANK_API_KEY") or None,
        "transient_streak": 0,
        "empty_streak": 0,
        "degrade_reason": None,
    }
    scored = []
    for i, cand in enumerate(candidates):
        scored.append(score.score_candidate(cand, run_state))
        if i < len(candidates) - 1:
            time.sleep(sleep_seconds)
    if run_state["firecrawl_degraded"]:
        if run_state["degrade_reason"] == "transient_streak":
            reason = (
                f"{score.TRANSIENT_STREAK_LIMIT} consecutive transient failures "
                "(persistent rate limiting) — circuit broken"
            )
        elif run_state["degrade_reason"] == "empty_streak":
            reason = (
                f"{score.EMPTY_STREAK_LIMIT} consecutive 200-with-no-results "
                "(soft rate limiting, credits still consumed) — circuit broken"
            )
        else:
            reason = "SERP source (serper/firecrawl) quota exhausted mid-run"
        print(
            f"[score] {reason} — remaining candidates degraded to Estimated",
            file=sys.stderr,
        )

    category_context = score.score_category_context(label, run_state)

    # 机会分：必须在 score 之后（依赖 difficulty_label 与竞品域名数）。
    # Measured 才出数字，Estimated 一律 NOT_SCORED——不给假精确。
    opp_stats = opportunity.score_all(scored)
    print(
        f"[opportunity] {opp_stats['opportunity_scored']} scored / "
        f"{opp_stats['opportunity_not_scored']} NOT_SCORED",
        file=sys.stderr,
    )

    for connector in sorted(run_state.get("quota_warnings", ())):
        print(
            f"[usage] {connector} is at or above 80% of its known free monthly quota",
            file=sys.stderr,
        )

    clusters = cluster.cluster_candidates(scored)

    # Gap 分析：有站点文章就比对（site-pages 默认带；product-specs 只有显式给
    # --site-root 才激活）。articles 为空时 analyze 返回 inactive，不写 gap.md。
    gap_stats = None
    gap_site = site_root if site_root is not None else (
        Path.cwd() if seed_source == "site-pages" else None
    )
    if gap_site is not None:
        articles = site_seeds.load_articles(gap_site)
        onpage = site_seeds.coverage_docs(gap_site)
        gap_stats = gap.analyze(scored, articles, onpage=onpage,
                                ignore_covered=ignore_covered)
        if gap_stats["active"]:
            # 剔除名单从上游带下来（词已不在 candidates 里），报告文末留档
            gap_stats["blacklisted"] = len(blacklisted_removed)
            gap_stats["blacklisted_words"] = [
                {"text": cand["text"], "entry": entry}
                for cand, entry in blacklisted_removed
            ]
            print(
                f"[gap] {gap_stats['covered']} covered / {gap_stats['gap']} gap "
                f"vs {gap_stats['articles']} articles + "
                f"{gap_stats['onpage']} on-page docs",
                file=sys.stderr,
            )
            if ignore_covered:
                print(
                    "[gap] ignore-covered: existing articles treated as "
                    "rewrite targets, covered comparison disabled",
                    file=sys.stderr,
                )

    # 显式传 output_root：Python 默认参数在函数定义时绑定，调用时读 report 模块
    # 属性才能被测试 monkeypatch 感知（原版 main.py 的同一条注释，语义未变）。
    root = output_root if output_root is not None else report.OUTPUT_ROOT
    report.write_report(
        category, scored, clusters, category_context,
        snapshot=snapshot, output_root=root, gap_stats=gap_stats,
    )
    print(f"[report] written to {root / category}/", file=sys.stderr)
    return 0


def run_summary(shop: str, category: str, **kwargs) -> dict:
    """跑 run() 并返回机器可读摘要（--json 用）。摘要只含计数与路径，
    不含候选词全文——全文在输出目录的 candidates.json 里。"""
    root = kwargs.get("output_root") or report.OUTPUT_ROOT
    code = run(shop, category, **kwargs)
    summary = {
        "ok": code == 0,
        "exit_code": code,
        "shop": shop,
        "category": category,
        "seed_source": kwargs.get("seed_source", "product-specs"),
        "output_dir": str(root / category) if code == 0 else None,
    }
    if code == 0:
        candidates = json.loads(
            (root / category / "candidates.json").read_text(encoding="utf-8")
        )
        summary["candidate_count"] = len(candidates)
        summary["estimated_count"] = sum(
            1 for c in candidates if c.get("difficulty_label") == "Estimated"
        )
        summary["measured_count"] = sum(
            1 for c in candidates if c.get("difficulty_label") == "Measured"
        )
        # content_status 只有 gap 阶段激活过才存在；缺失即本次没跑 gap 分析
        if candidates and "content_status" in candidates[0]:
            summary["gap_count"] = sum(
                1 for c in candidates if c.get("content_status") == "gap"
            )
            summary["covered_count"] = sum(
                1 for c in candidates if c.get("content_status") == "covered"
            )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="keyword-research",
        description="关键词研究流水线：seed → autocomplete 扩展 → classify → "
                    "score → cluster → report。产出只写输出目录，不碰项目内容。",
    )
    parser.add_argument("--shop", default="zhihewood", help="抓取数据的店铺目录名（product-specs 用）")
    parser.add_argument("--category", required=True, help="品类/输出子目录名")
    parser.add_argument(
        "--seed-source", choices=SEED_SOURCES, default="product-specs",
        help="种子适配器：product-specs（gde-factory 抓取数据）或 "
             "site-pages（站点工具页/FAQ/文章 frontmatter）",
    )
    parser.add_argument(
        "--site-root", default=None,
        help="站点仓库根目录（site-pages 用；默认当前工作目录）",
    )
    parser.add_argument(
        "--profile", choices=tuple(classify.PROFILES), default=None,
        help="意图分类信号集（默认按 seed-source 推导：b2b / consumer）",
    )
    parser.add_argument(
        "--no-snapshot", action="store_true",
        help="不归档历史快照（默认每轮自动归档到 history/<date>_<HHMMSS>/）",
    )
    parser.add_argument(
        "--output-dir", default=None,
        help="输出根目录（默认 report.OUTPUT_ROOT，即 CWD 下 output/）",
    )
    parser.add_argument(
        "--ignore-covered", action="store_true",
        help="忽略现有文章的 covered 判定（整站重写场景：占位/示例文不再"
             "吞掉高价值选题，全部候选回吐为 gap）",
    )
    parser.add_argument(
        "--site-mode", choices=classify.SITE_MODES, default=None,
        help="站点模式：affiliate=C 端导购/联盟内容站、b2b=采购批发站"
             "（缺省按 profile 推导：consumer→affiliate、b2b→b2b）",
    )
    parser.add_argument(
        "--json", action="store_true", dest="as_json",
        help="stdout 输出机器可读 JSON 摘要（进度仍走 stderr）",
    )
    parser.add_argument(
        "--sleep", type=float, default=None,
        help=f"每次网络调用间的限速秒数（默认 {CALL_SLEEP_SECONDS}；批量跑可压低）",
    )
    parser.add_argument(
        "--alphabet-soup", action="store_true",
        help="对 top-N 高频候选追加 '<词> a' .. '<词> z' 扩词查询（可选，默认关）",
    )
    parser.add_argument(
        "--intent-templates", action="store_true",
        help="对 top-N 高频候选追加意图修饰词模板查询（free/online/how to/vs/"
             "without watermark，可选，默认关）",
    )
    return parser


def main(argv=None) -> int:
    # .env 找运行目录（headless 部署时工作目录即配置目录），找不到就只读进程 env。
    load_env_file(Path.cwd() / ".env")
    # 模块 import 早于 .env 注入，这里重新解析一次，让 .env 里的
    # SCRAPER_OUTPUT_ROOT 生效（进程 env 优先级不变，default_scraper_root 内部保证）。
    seed.SCRAPER_OUTPUT_ROOT = seed.default_scraper_root()
    args = build_parser().parse_args(argv)
    output_root = Path(args.output_dir) if args.output_dir else None
    site_root = Path(args.site_root) if args.site_root else None
    run_kwargs = dict(
        snapshot=not args.no_snapshot, output_root=output_root, sleep_seconds=args.sleep,
        seed_source=args.seed_source, site_root=site_root, profile=args.profile,
        alphabet_soup=args.alphabet_soup,
        intent_templates=seed.INTENT_TEMPLATES if args.intent_templates else (),
        ignore_covered=args.ignore_covered,
        site_mode=args.site_mode,
    )
    if args.as_json:
        summary = run_summary(args.shop, args.category, **run_kwargs)
        print(json.dumps(summary, ensure_ascii=False))
        return summary["exit_code"]
    return run(args.shop, args.category, **run_kwargs)


if __name__ == "__main__":
    sys.exit(main())
