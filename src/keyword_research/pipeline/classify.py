# pipeline/classify.py
"""pipeline/classify.py — Phase Classify: 规则式意图标签 + GEO 友好标记
（spec Requirement 3）。三个标签维度互不排斥。

profile 开关（本仓库相对 gde-factory 原版的扩展）：
  - b2b：B2B 采购漏斗信号（wholesale/OEM/MOQ...），服务 product-specs 种子源。
  - consumer：消费端工具类站点信号（free/best/online...），服务 site-pages 种子源
    ——原版的 B2B 信号对 bg-remover 这类站点完全无效，一个词都标不上。
GEO 问句判定两个 profile 共用一套开头词，consumer 另补口语问句形态。
"""
from __future__ import annotations

PROFILES = {
    "b2b": {
        "bofu": ["wholesale", "oem", "moq", "supplier", "manufacturer"],
        "mofu": ["how to", "guide", "vs", "review"],
    },
    "consumer": {
        # 交易/转化意图：访客离「用上工具/下载/掏钱」最近的词
        "bofu": ["free", "download", "online", "best", "alternative", "no watermark"],
        # 信息意图：教程、对比、评测——博客承接的主力
        "mofu": ["how to", "guide", "vs", "review", "why", "what is", "compare"],
    },
}

GEO_QUESTION_STARTS = [
    "what is", "what are", "how to", "how do", "why", "best way to", "which",
    # consumer 口语问句形态（GEO：可直接改写成 FAQ 问答对）
    "can i", "can you", "is it", "does", "do i", "how can", "how long",
    "how much", "should i", "what happens", "when to",
]

# 站点模式（--site-mode）：affiliate=C 端导购/内容站（Amazon/Etsy 联盟），
# b2b=采购/批发站。决定搜索语言词的词面意图规则；profile 信号集仍按
# seed-source 推导（consumer↔affiliate、b2b↔b2b 的默认对应见 SITE_MODE_FOR）。
SITE_MODES = ("affiliate", "b2b")
SITE_MODE_FOR = {"consumer": "affiliate", "b2b": "b2b"}

# 搜索语言词的词面补标（manual_seed + is_expansion 专用）。Autocomplete 联想词
# 没有 modifier 信号、人工种子又多是光杆名词短语，profile 信号（站内操作词
# 为主）对它们几乎全部失灵——burlnest 实测 162 个扩展词 0 标签，机会分的
# 意图维度整轮失效（intent_value 恒为 1）。这里按词面规则补标，只在对应维度
# 尚未被 profile 标上时追加，不改任何已有判定。
#
# affiliate：C 端购买意图词面（渠道/价格带/定制/人群场景）。**不含 sale**——
#   wholesale 是它的子串，会把 B2B 词误标成 BOFU（burlnest 实测踩过）。
# b2b：批发采购词面（wholesale/oem/moq 由 profile 信号覆盖，这里补 bulk 等）。
SURFACE_RULES = {
    "affiliate": {
        "BOFU": ["best", " vs ", "price", "cheap", "buy", "discount",
                 "amazon", "etsy", "ebay", "walmart", " under ",
                 " custom ", "personalized", "with photo"],
        "MOFU": ["ideas", "guide", "diy", "how to", "quotes", "sayings",
                 "meaning", "examples", "plans", "choosing", "caring",
                 " for "],
    },
    "b2b": {
        "BOFU": ["bulk", "private label"],
        "MOFU": ["ideas", "guide", "how to"],
    },
}


def _is_search_language(candidate: dict) -> bool:
    """人工种子与 Autocomplete 扩展词都是搜索语言（区别于站内操作文案）。"""
    return bool(candidate.get("is_expansion")) or (
        candidate.get("source_dimension") == "manual_seed"
    )


def classify_candidate(candidate: dict, profile: str = "b2b",
                       site_mode: str | None = None) -> dict:
    signals = PROFILES[profile]
    if site_mode is None:
        site_mode = SITE_MODE_FOR.get(profile, "affiliate")
    text = candidate["text"].lower()
    intent_tags = []
    if any(sig in text for sig in signals["bofu"]):
        intent_tags.append("BOFU")
    if any(sig in text for sig in signals["mofu"]):
        intent_tags.append("MOFU")
    if _is_search_language(candidate):
        for tag, rules in SURFACE_RULES[site_mode].items():
            if tag not in intent_tags and any(sig in text for sig in rules):
                intent_tags.append(tag)
    geo_friendly = text.strip().endswith("?") or any(
        text.startswith(s) for s in GEO_QUESTION_STARTS
    )
    candidate["intent_tags"] = intent_tags
    candidate["geo_friendly"] = geo_friendly
    return candidate
