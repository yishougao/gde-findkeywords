"""pipeline/gap.py — Phase Gap: 候选词 vs 站点现有内容的内容缺口分析。

回答的问题不是「哪些词有流量」（score 阶段已答），而是「下一篇该写什么」：
每个候选词比对两类站内已有内容——文章（title/excerpt/tags/seo.keywords）
与工具页文案（onpage：FAQ/页面标题/描述，来自 site_seeds.coverage_docs）。

判定语义（2026-12 决策）：covered/gap 只与正式文章（src/content）比对——
工具页短标题/步骤/FAQ 不算「已有博客承接」，passport vs id photos 这类高价值
选题不再被工具页 FAQ 误杀进 covered。工具页文案降级为提示：gap 词被工具页
覆盖时标 onpage_mentioned=<doc id>（不影响 content_status，报告展示）。

匹配是词集重叠的规则式实现（去停用词后按覆盖率判定），不引入 embedding：
候选词与文章标题同源（都来自站点文案或同一主题），重叠率已经足够区分；
Estimated 级别的模糊匹配交给人工复核，不在本阶段装准确。
"""
from __future__ import annotations

import re
from pathlib import Path

from . import topics

# tokenize 从 textnorm 引入并保留在本模块命名空间：gap 的测试与调用方按
# `gap.tokenize` 使用，分词口径的唯一出处在 textnorm（见其 docstring）。
from .textnorm import tokenize

# covered 判定：候选词内容词（去停用词）被单篇文章覆盖率的阈值。0.6 是
# 「标题几乎同义、只差几个修饰词」与「同主题但问的是另一件事」的分界，
# 用 bg-remover 5 篇真实文章人工核对过两侧的典型样例。
COVERAGE_THRESHOLD = 0.6
# 至少命中 2 个内容词：单词匹配（如 "compression"）太弱，不算覆盖。
MIN_MATCHED_TOKENS = 2


def load_blacklist(path: Path) -> set[str]:
    """运行目录 blacklist.txt：每行一个词/短语，`#` 注释与空行忽略，小写归一。

    与 .env / seeds.yaml 同一约定（配置找运行目录）。文件不存在返回空集——
    黑名单是可选增强，不配置不报错。"""
    if not path.is_file():
        return set()
    entries = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip().lower()
        if entry:
            entries.add(entry)
    return entries


def _raw_words(text: str) -> list[str]:
    """黑名单匹配专用分词：只小写化 + 去标点，**不**去停用词/单字母。

    与 tokenize 的口径刻意不同——「a to z memorial」「to diamonds」这类词条
    去掉停用词后会塌缩成单个泛词（memorial/diamonds），把正常选题误杀。
    黑名单按原样词序做连续子序列匹配。"""
    return re.findall(r"[a-z0-9]+", text.lower())


def _plural_tol(word: str, base: str) -> bool:
    """单复数容错：tattoo↔tattoos、box↔boxes、lyric↔lyrics。"""
    return (word == base or word == base + "s" or word == base + "es"
            or base == word + "s")


def _blacklist_hit(text: str, blacklist: set[str]) -> str | None:
    """命中返回黑名单里的词条目，未命中返回 None。

    词条与候选词都按 _raw_words 切词，做连续子序列匹配 + 单复数容错：
    entry "box cutter" 命中 "personalized box cutters"，entry "tattoo" 命中
    "dog memorial tattoo"。"""
    if not blacklist:
        return None
    words = _raw_words(text)
    for entry in sorted(blacklist):
        phrase = _raw_words(entry)
        n = len(phrase)
        if not n or n > len(words):
            continue
        for i in range(len(words) - n + 1):
            window = words[i:i + n]
            if all(_plural_tol(w, b) for w, b in zip(window, phrase)):
                return entry
    return None


def coverage(cand_tokens: set[str], article_tokens: set[str]) -> float:
    if not cand_tokens:
        return 0.0
    return len(cand_tokens & article_tokens) / len(cand_tokens)


def suggest_collection(candidate: dict) -> str:
    """gap 词的建议承接集合（bg-remover 三集合）：

    reviews ← 对比/排行形态（vs、compare、best、alternative）
    guides  ← 操作形态（how to / how do / step）
    research← 解释/原因形态（why、what is）与其余信息词

    只对 gap 有意义；covered 词站内已有内容，不需要建议。"""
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


def analyze(candidates: list[dict], articles: list[dict],
            onpage: list[dict] | None = None,
            ignore_covered: bool = False,
            blacklist: set[str] | None = None) -> dict:
    """给每个候选词就地标注 content_status，并返回汇总统计。

    covered/gap 只与正式文章（articles，src/content）比对；onpage（工具页
    文案）只作提示：gap 词被工具页覆盖时标 onpage_mentioned=<doc id>，
    不改 content_status（见模块 docstring 判定语义）。

    ignore_covered=True（整站重写场景，--ignore-covered）：现有文章全部视为
    待重写，不做 covered 比对——占位/示例文的泛词标题会把高价值选题误判成
    covered（burlnest 实测：under 100 / with photo 等钱袋子词被 11 篇占位文
    承接），重写时这些词必须全部回吐为选题。

    blacklist（运行目录 blacklist.txt）：gap 路径上命中噪音词条的候选降级为
    content_status="blacklisted"——不进选题清单（topics/gap 段），单独列在
    报告文末。只作用于 gap 路径：本就 covered 的词保持 covered 不动。

    articles 为空时返回空统计、不标注——没有正式文章可比时全量 gap 是同义
    反复（工具页不参与判定，自然也不激活），调用方（cli）据此跳过 gap.md。"""
    if not articles:
        return {"articles": 0, "onpage": len(onpage or []), "covered": 0,
                "gap": 0, "active": False}

    def tokens_of(doc: dict) -> set[str]:
        return tokenize(
            " ".join([
                doc.get("title", ""),
                doc.get("excerpt", ""),
                doc.get("category", ""),
                " ".join(doc.get("tags", [])),
                " ".join(doc.get("keywords", [])),
            ])
        )

    article_tokens = [(doc, tokens_of(doc)) for doc in articles]
    onpage_tokens = [(doc, tokens_of(doc)) for doc in (onpage or [])]

    covered = gap_count = blacklisted = 0
    for cand in candidates:
        cand_tokens = tokenize(cand["text"])
        # 单内容词候选（如步骤标题「Download」）永远凑不满 MIN_MATCHED_TOKENS 个
        # 匹配词，结构性必然判 gap——不标注 content_status，选题清单（gap.md 按
        # content_status=="gap" 过滤）就不会出现「Download — BOFU」这类垃圾选题；
        # 候选词本身仍留在 candidates.json 可追溯。
        if len(cand_tokens) < MIN_MATCHED_TOKENS:
            continue
        if not ignore_covered:
            best_id, best_tokens, best_cov = None, set(), 0.0
            for doc, tokens in article_tokens:
                cov = coverage(cand_tokens, tokens)
                if cov > best_cov:
                    best_id, best_tokens, best_cov = doc["id"], tokens, cov
            matched = len(cand_tokens & best_tokens)
            if best_cov >= COVERAGE_THRESHOLD and matched >= MIN_MATCHED_TOKENS:
                cand["content_status"] = "covered"
                cand["covered_by"] = best_id
                covered += 1
                continue
        # gap 路径（ignore_covered 时全部候选走这里）
        hit = _blacklist_hit(cand["text"], blacklist or set())
        if hit:
            cand["content_status"] = "blacklisted"
            cand["blacklist_entry"] = hit  # 命中的词条目，报告展示
            blacklisted += 1
            continue
        cand["content_status"] = "gap"
        cand["suggested_collection"] = suggest_collection(cand)
        gap_count += 1
        # 工具页提示（不影响判定，判定语义见模块 docstring）：同一套阈值
        # 下工具页文案是否已提及该问题，写稿前作参考。
        hint_id, hint_cov = None, 0.0
        for doc, tokens in onpage_tokens:
            cov = coverage(cand_tokens, tokens)
            if (cov >= COVERAGE_THRESHOLD and cov > hint_cov
                    and len(cand_tokens & tokens) >= MIN_MATCHED_TOKENS):
                hint_id, hint_cov = doc["id"], cov
        if hint_id:
            cand["onpage_mentioned"] = hint_id

    # 语义主题：只对 gap 词聚合（covered 已有归宿，blacklisted 是噪音，都不需要
    # 选题分组）。给每个 gap 词标 topic，报告按主题出选题清单——144 个平铺词
    # 读不下去。
    gap_words = [c for c in candidates if c.get("content_status") == "gap"]
    topic_groups = topics.group_topics([c["text"] for c in gap_words])
    member_topic = {}
    for group in topic_groups:
        for member in group["members"]:
            member_topic[member] = group["label"]
    for cand in gap_words:
        cand["topic"] = member_topic.get(cand["text"], cand["text"])

    return {"articles": len(articles), "onpage": len(onpage or []),
            "covered": covered, "gap": gap_count,
            "blacklisted": blacklisted, "ignore_covered": ignore_covered,
            "active": True, "topics": topic_groups}


def render_gap_md(category: str, candidates: list[dict], stats: dict) -> str:
    """gap.md：头部按语义主题出选题清单，其后按建议集合平铺，covered 殿后。"""
    lines = [
        f"# {category} — Content Gap",
        "",
        f"- 现有文章：{stats['articles']} 篇",
    ]
    if stats.get("onpage"):
        lines.append(
            f"- 站内工具页文案：{stats['onpage']} 条（FAQ/标题/描述，"
            "仅作提示，不计入 covered）"
        )
    lines += [
        ("- covered（--ignore-covered 已忽略现有文章，全部回吐为选题）：0"
         if stats.get("ignore_covered")
         else f"- covered（正式文章已承接）：{stats['covered']}"),
        f"- gap（没人写，选题候选）：{stats['gap']}",
    ]
    if stats.get("blacklisted"):
        lines.append(
            f"- 已按 blacklist.txt 剔除的噪音词：{stats['blacklisted']} 个"
            "（降级为 blacklisted，列于文末，不进选题清单）"
        )
    lines += [
        f"- 语义主题：{len(stats.get('topics', []))} 个",
        "",
        "> covered 只比对正式文章（src/content）；工具页文案仅作提示"
        "（onpage_mentioned，不影响判定）。匹配为词集重叠规则式（去停用词，"
        "覆盖率阈值 0.6），Estimated 级判断，选题前建议人工过一眼 covered "
        "列表确认没有误判。",
        "",
    ]

    gaps = [c for c in candidates if c.get("content_status") == "gap"]

    # 选题主体：按语义主题归组（一个主题 ≈ 一篇可写的稿子），组内按机会分降序
    topics_list = stats.get("topics") or []
    if topics_list:
        lines.append("## 选题主题（按语义聚合，组内机会分降序）")
        lines.append("")
        for group in topics_list:
            members = [c for c in gaps if c.get("topic") == group["label"]]
            members.sort(key=_opportunity_sort_key)
            top = members[0] if members else {}
            collection = top.get("suggested_collection", "research")
            lines.append(
                f"### {group['label']}（{group['size']} 词 → 建议 {collection}）"
            )
            lines.append("")
            for cand in members:
                lines.append(f"- {_gap_line(cand)}")
            lines.append("")

    for collection in ("guides", "research", "reviews"):
        group = [c for c in gaps if c.get("suggested_collection") == collection]
        if not group:
            continue
        lines.append(f"## gap → {collection}（{len(group)}）")
        lines.append("")
        for cand in group:
            lines.append(f"- {_gap_line(cand)}")
        lines.append("")

    noise = [c for c in candidates
             if c.get("content_status") == "blacklisted"]
    if noise:
        lines.append(f"## 已剔除噪音词（blacklist.txt，{len(noise)}）")
        lines.append("")
        for cand in noise:
            lines.append(
                f"- {cand['text']}（命中 `{cand['blacklist_entry']}`）"
            )
        lines.append("")

    covered = [c for c in candidates if c.get("content_status") == "covered"]
    if covered:
        lines.append(f"## covered（{len(covered)}）")
        lines.append("")
        for cand in covered:
            lines.append(f"- {cand['text']} → `{cand['covered_by']}`")
        lines.append("")
    return "\n".join(lines)


def _gap_line(cand: dict) -> str:
    tags = "/".join(cand.get("intent_tags", [])) or "untagged"
    geo = " · GEO" if cand.get("geo_friendly") else ""
    diff = cand.get("difficulty_label", "N/A")
    opp = cand.get("opportunity")
    if opp is None:
        opp_text = ""
    elif opp == "NOT_SCORED":
        opp_text = " — opp: NOT_SCORED"
    else:
        opp_text = f" — opp: {opp}"
    hint = cand.get("onpage_mentioned")
    hint_text = f" — 工具页已提及 `{hint}`" if hint else ""
    return f"**{cand['text']}** — {tags}{geo} — difficulty: {diff}{opp_text}{hint_text}"


def _opportunity_sort_key(cand: dict):
    """组内排序：NOT_SCORED（无数值）恒后，其余按机会分降序。"""
    opp = cand.get("opportunity")
    if opp is None or opp == "NOT_SCORED":
        return (0, 0.0)
    return (1, opp)
