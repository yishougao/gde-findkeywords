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

    opportunity = intent_value / (1 + Σ competitor_weight(domain))

分母按前 5 竞品域名逐个加权（2026-12 优化，识别弱竞品蓝海词）：弱竞品社群
域名（reddit/quora 等）权重 0.5——前排是 UGC 说明专业站没下场，容易排上去，
提分；高权重工具巨头（canva/adobe 等）权重 2——占满前 5 是 branded 战场，
难排，降分；中性域名 1（与旧公式逐域名等价）。分母 +1 避免 0 竞品时分数
无界。分数只在**同一次运行内**可比：不同轮次的 SERP 竞争格局不同，跨运行
排名没有意义（报告里写明）。
"""
from __future__ import annotations

# 本包标签语义的价值阶梯（不是上游四类的逐字翻译，见模块 docstring）
INTENT_VALUE = {"BOFU": 3, "MOFU": 2}
UNTAGGED_VALUE = 1

# 弱竞品社区域名：SERP 前列被 UGC 占据 = 专业站没下场 = 蓝海信号，提分。
# 以 . 结尾的条目按前缀匹配（forums. 匹配 forums.example.com）；发现新的
# 竞争形态在这里补（与 seed.NEGATIVE_PATTERNS 同一约定）。
WEAK_COMPETITOR_DOMAINS = (
    "reddit.com", "quora.com", "facebook.com", "forums.",
    "stackexchange.com", "tripadvisor.com", "pinterest.com",
)
# 高权重工具巨头：占满前 5 说明该词是工具站 branded 战场，降分。
GIANT_TOOL_DOMAINS = ("canva.com", "adobe.com", "remove.bg", "photoroom.com")

WEIGHT_WEAK = 0.5
WEIGHT_NEUTRAL = 1.0
WEIGHT_GIANT = 2.0

NOT_SCORED = "NOT_SCORED"
REASON_NO_DIFFICULTY = "difficulty input is Estimated (no SERP data this run)"


def _domain_matches(domain: str, pattern: str) -> bool:
    """去 www 后精确/后缀匹配；以 . 结尾的条目按前缀匹配。"""
    if pattern.endswith("."):
        return domain.startswith(pattern)
    return domain == pattern or domain.endswith("." + pattern)


def competitor_weight(domain: str) -> float:
    """单个竞品域名的竞争权重：巨头 2 / 弱竞品 0.5 / 中性 1。"""
    d = domain.lower()
    if d.startswith("www."):
        d = d[4:]
    if any(_domain_matches(d, p) for p in GIANT_TOOL_DOMAINS):
        return WEIGHT_GIANT
    if any(_domain_matches(d, p) for p in WEAK_COMPETITOR_DOMAINS):
        return WEIGHT_WEAK
    return WEIGHT_NEUTRAL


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
    domain_list = serp.get("competitor_domains") or []
    if domain_list:
        weights = [competitor_weight(d) for d in domain_list]
        effective = sum(weights)
        # 明细留在 candidates.json 便于人工核对排序依据（报告不额外渲染）
        candidate["opportunity_detail"] = {
            "effective_competitors": round(effective, 2),
            "weak": sum(1 for w in weights if w == WEIGHT_WEAK),
            "giant": sum(1 for w in weights if w == WEIGHT_GIANT),
        }
    else:
        # 信号只有 count 没有域名列表（旧数据/简化构造）：按中性权重折算，
        # 退化为旧公式，不虚构区分度。
        effective = float(serp.get("competitor_domain_count", 0))
    candidate["opportunity"] = round(
        candidate["intent_value"] / (1 + max(0.0, effective)), 2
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
        "formula": "intent_value / (1 + Σ competitor_weight(domain))",
        "note": (
            "Comparable within one run only; cross-run ranking is meaningless "
            "(SERP competition differs per run). NOT_SCORED when difficulty "
            "is Estimated — no number is fabricated without measured input."
        ),
    }
