"""pipeline/textnorm.py — 文本归一化的唯一出处（分词 + 停用词）。

gap（covered/gap 判定）与 topics（语义主题聚合）两个阶段都以「内容词」为
基础单位，口径必须完全一致——同一份停用词表、同一条分词规则，否则 A 阶段
认为是内容词的、B 阶段当噪声丢掉，两个阶段的数字就不可比。所以抽到独立
模块，谁都不许自带一份。
"""
from __future__ import annotations

import re

# 英文停用词 + 站点高频功能词：不参与匹配，否则 "how to get a ... on ..." 这类
# 结构词会把不同主题的候选词与文章错误地拉近。
STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with",
    "your", "my", "our", "is", "it", "this", "that", "do", "does", "can",
    "i", "you", "we", "at", "by", "from", "as", "be", "are", "was", "not",
    "no", "any", "how", "what", "why", "when", "which", "who", "its", "into",
    "than", "then", "there", "here", "their", "them", "they", "he", "she",
    "have", "has", "had", "will", "would", "should", "could", "about",
}


def tokenize(text: str) -> set[str]:
    """小写 + 去标点 + 去停用词 + 去单字母碎片。"""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}
