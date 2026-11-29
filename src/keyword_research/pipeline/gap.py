"""pipeline/gap.py — Phase Gap: 候选词 vs 站点现有文章的内容缺口分析。

回答的问题不是「哪些词有流量」（score 阶段已答），而是「下一篇该写什么」：
每个候选词比对现有文章的 title/excerpt/tags/seo.keywords，标 covered（已有
文章承接）或 gap（没人写），gap 词给出建议承接集合（guides/research/reviews
——对应 bg-remover content.schema.yaml 的三个 collection，写文章选类型 =
放进哪个目录）。

匹配是词集重叠的规则式实现（去停用词后按覆盖率判定），不引入 embedding：
候选词与文章标题同源（都来自站点文案或同一主题），重叠率已经足够区分；
Estimated 级别的模糊匹配交给人工复核，不在本阶段装准确。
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

# covered 判定：候选词内容词（去停用词）被单篇文章覆盖率的阈值。0.6 是
# 「标题几乎同义、只差几个修饰词」与「同主题但问的是另一件事」的分界，
# 用 bg-remover 5 篇真实文章人工核对过两侧的典型样例。
COVERAGE_THRESHOLD = 0.6
# 至少命中 2 个内容词：单词匹配（如 "compression"）太弱，不算覆盖。
MIN_MATCHED_TOKENS = 2


def tokenize(text: str) -> set[str]:
    """小写 + 去标点 + 去停用词 + 去单字母碎片。"""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 1}


def coverage(cand_tokens: set[str], article_tokens: set[str]) -> float:
    if not cand_tokens:
        return 0.0
    return len(cand_tokens & article_tokens) / len(cand_tokens)


def suggest_collection(candidate: dict) -> str:
    """gap 词的建议承接集合（bg-remover 三集合）：

    reviews ← 对比/排行形态（vs、compare、best、alternative）
    guides  ← 操作形态（how to / how do / step）
    research← 解释/原因形态（why、what is）与其余信息词

    只对 gap 有意义；covered 词已有文章承接，不需要建议。"""
    text = candidate["text"].lower()
    if (
        " vs " in f" {text} "
        or "compare" in text or "comparison" in text
        or text.startswith("best ") or "alternative" in text
    ):
        return "reviews"
    if text.startswith("how to") or text.startswith("how do") or "step by step" in text:
        return "guides"
    return "research"


def analyze(candidates: list[dict], articles: list[dict]) -> dict:
    """给每个候选词就地标注 content_status，并返回汇总统计。

    articles 为空时直接返回空统计、不标注——「没有文章」时全量 gap 是同义
    反复，报告价值为零，调用方（cli）据此跳过 gap.md。"""
    if not articles:
        return {"articles": 0, "covered": 0, "gap": 0, "active": False}

    article_tokens = [
        (article, tokenize(
            " ".join([
                article.get("title", ""),
                article.get("excerpt", ""),
                article.get("category", ""),
                " ".join(article.get("tags", [])),
                " ".join(article.get("keywords", [])),
            ])
        ))
        for article in articles
    ]

    covered = gap_count = 0
    for cand in candidates:
        cand_tokens = tokenize(cand["text"])
        best_id, best_tokens, best_cov = None, set(), 0.0
        for article, tokens in article_tokens:
            cov = coverage(cand_tokens, tokens)
            if cov > best_cov:
                best_id, best_tokens, best_cov = article["id"], tokens, cov
        matched = len(cand_tokens & best_tokens)
        if best_cov >= COVERAGE_THRESHOLD and matched >= MIN_MATCHED_TOKENS:
            cand["content_status"] = "covered"
            cand["covered_by"] = best_id
            covered += 1
        else:
            cand["content_status"] = "gap"
            cand["suggested_collection"] = suggest_collection(cand)
            gap_count += 1
    return {"articles": len(articles), "covered": covered, "gap": gap_count,
            "active": True}


def render_gap_md(category: str, candidates: list[dict], stats: dict) -> str:
    """gap.md：gap 词按建议集合分组（选题排期主体），covered 列表殿后。"""
    lines = [
        f"# {category} — Content Gap",
        "",
        f"- 现有文章：{stats['articles']} 篇",
        f"- covered（已有文章承接）：{stats['covered']}",
        f"- gap（没人写，选题候选）：{stats['gap']}",
        "",
        "> 匹配为词集重叠规则式（去停用词，覆盖率阈值 0.6），Estimated 级判断，"
        "选题前建议人工过一眼 covered 列表确认没有误判。",
        "",
    ]

    gaps = [c for c in candidates if c.get("content_status") == "gap"]
    for collection in ("guides", "research", "reviews"):
        group = [c for c in gaps if c.get("suggested_collection") == collection]
        if not group:
            continue
        lines.append(f"## gap → {collection}（{len(group)}）")
        lines.append("")
        for cand in group:
            tags = "/".join(cand.get("intent_tags", [])) or "untagged"
            geo = " · GEO" if cand.get("geo_friendly") else ""
            diff = cand.get("difficulty_label", "N/A")
            lines.append(f"- **{cand['text']}** — {tags}{geo} — difficulty: {diff}")
        lines.append("")

    covered = [c for c in candidates if c.get("content_status") == "covered"]
    if covered:
        lines.append(f"## covered（{len(covered)}）")
        lines.append("")
        for cand in covered:
            lines.append(f"- {cand['text']} → `{cand['covered_by']}`")
        lines.append("")
    return "\n".join(lines)
