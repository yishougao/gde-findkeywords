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


def classify_candidate(candidate: dict, profile: str = "b2b") -> dict:
    signals = PROFILES[profile]
    text = candidate["text"].lower()
    intent_tags = []
    if any(sig in text for sig in signals["bofu"]):
        intent_tags.append("BOFU")
    if any(sig in text for sig in signals["mofu"]):
        intent_tags.append("MOFU")
    geo_friendly = text.strip().endswith("?") or any(
        text.startswith(s) for s in GEO_QUESTION_STARTS
    )
    candidate["intent_tags"] = intent_tags
    candidate["geo_friendly"] = geo_friendly
    return candidate
