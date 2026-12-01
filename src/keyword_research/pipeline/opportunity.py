"""pipeline/opportunity.py — Phase Prioritize: 机会分（选题优先级）。

思想取自内容营销方法论的 `Opportunity = (Volume × Intent Value) / Difficulty`
与「关键输入未知则 NOT_SCORED」两条规则，但**按本工具的信号集重实现**：

  - 上游的 Volume（搜索量）我们没有——keyless 路线不装量级数据。照抄公式
    就得编一个假 Volume，那是把推断冒充实测（违反本包核心纪律）。所以分子
    只用我们真有的：意图价值（规则标签，Calculated）+ 竞争分母（Firecrawl
    SERP 实测竞品域名数，Measured）。
  - 上游的四类意图（信息/导航/商业/交易）我们没有逐字对应——本包的标签是
    BOFU/MOFU 两族，语义更粗。映射按**本包标签语义**定：BOFU 3 / MOFU 2 /
    无标签 1，是适配不是翻译。
  - 上游 NOT_SCORED 规则原样保留且从严：竞争输入是 Estimated（SERP 没拿到
    数据）时一律 NOT_SCORED，绝不给出看似可比的数字。

公式（Measured 才计算）：

    opportunity = intent_value / (1 + competitor_domain_count)

分母 +1 避免 0 竞品时分数无界；竞品域名为 1..5（Firecrawl limit=5），故
Measured 时分母恒 ≥2，分数区间 [0.33, 1.5]。分数只在**同一次运行内**可比：
不同轮次的 SERP 竞争格局不同，跨运行排名没有意义（报告里写明）。
"""
from __future__ import annotations

# 本包标签语义的价值阶梯（不是上游四类的逐字翻译，见模块 docstring）
INTENT_VALUE = {"BOFU": 3, "MOFU": 2}
UNTAGGED_VALUE = 1

NOT_SCORED = "NOT_SCORED"
REASON_NO_DIFFICULTY = "difficulty input is Estimated (no SERP data this run)"


def intent_value(tags: list[str]) -> int:
    """BOFU 3 / MOFU 2 / 两者都有取最高 / 无标签 1（保守默认，不虚高）。"""
    if not tags:
        return UNTAGGED_VALUE
    return max(INTENT_VALUE.get(tag, UNTAGGED_VALUE) for tag in tags)


def score_opportunity(candidate: dict) -> dict:
    """就地标注 opportunity（float 或 NOT_SCORED）与 intent_value。

    从严规则：difficulty_label 不是 Measured 就 NOT_SCORED——本包里它只有在
    Firecrawl 返回非空竞品域名时才是 Measured，所以这条规则等价于「没有实测
    竞争数据就不打分」。"""
    candidate["intent_value"] = intent_value(candidate.get("intent_tags", []))

    if candidate.get("difficulty_label") != "Measured":
        candidate["opportunity"] = NOT_SCORED
        candidate["opportunity_reason"] = REASON_NO_DIFFICULTY
        candidate["opportunity_evidence"] = "Estimated"
        return candidate

    # SERP 信号槽位按源回退（与 report._serp_signal 同序）：score 按运行配置
    # 写 signals["serper"] / signals["searxng"] / signals["firecrawl"]。
    signals = candidate.get("signals") or {}
    serp = signals.get("serper") or signals.get("searxng") or signals.get("firecrawl") or {}
    domains = serp.get("competitor_domain_count", 0)
    candidate["opportunity"] = round(
        candidate["intent_value"] / (1 + max(0, domains)), 2
    )
    # 派生分：输入是 Measured（竞争）+ Calculated（意图规则），如实标 Calculated
    candidate["opportunity_evidence"] = "Calculated"
    candidate.pop("opportunity_reason", None)
    return candidate


def score_all(candidates: list[dict]) -> dict:
    """批量打分，返回汇总（供 --json 摘要与报告头部）。"""
    scored = not_scored = 0
    for cand in candidates:
        score_opportunity(cand)
        if cand["opportunity"] == NOT_SCORED:
            not_scored += 1
        else:
            scored += 1
    return {
        "opportunity_scored": scored,
        "opportunity_not_scored": not_scored,
        "formula": "intent_value / (1 + competitor_domain_count)",
        "note": (
            "Comparable within one run only; cross-run ranking is meaningless "
            "(SERP competition differs per run). NOT_SCORED when difficulty "
            "is Estimated — no number is fabricated without measured input."
        ),
    }
