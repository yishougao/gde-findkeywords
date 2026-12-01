"""pipeline/topics.py — 语义主题聚合：把平铺候选词归成可读的主题簇。

与 cluster.py 的分工：cluster 按**来源**分组（品类/页面 × 文案类型，可追溯），
本模块按**语义**分组（词面相似），服务的是选题排期——144 个 gap 词平铺没人
读得下去，归成「transparent png (32) / id photo (18)」才像选题清单。

算法思想（token 相似度聚类的通行做法）：
  - 分词复用 textnorm.tokenize（停用词表同一份，两个阶段对"什么算内容词"
    口径一致）
  - 相似度 = 0.6×普通 Jaccard + 0.4×IDF 加权 Jaccard——纯 Jaccard 会被
    "background/photo" 这类高频词拉平，IDF 加权让稀有词（"passport"/"webp"）
    拿到更大话语权
  - 贪心质心分配，不做单链合并：A~B、B~C 不等于 A~C，逐条归入最相似的簇
    而不是让相似度沿链条传导（否则一个长尾词能把两个无关主题缝在一起）
  - 阈值之下自成一簇，不硬塞

不引入 embedding/ML：候选词同源（站点文案 + Autocomplete 扩展），词面相似
已够分主题；装准确度更高的方案要引依赖，违背本包零第三方依赖的立场。
"""
from __future__ import annotations

import math
from collections import Counter

from .textnorm import tokenize

# 相似度阈值：低于此值自成一簇。0.15 是「同主题词面重叠」与「只是共用一个
# 泛词」的分界，用 bg-remover 真实候选词核对过：低于它会把 id-photo 与
# photo-quality 缝在一起。
DEFAULT_THRESHOLD = 0.15
# 普通 Jaccard 与 IDF 加权的配比
PLAIN_WEIGHT = 0.6
IDF_WEIGHT = 0.4
# 运行内 DF 过滤：出现率超过此值的泛词不参与相似度（burlnest 实测 "box"/
# "gift" 把 pet ashes 组与 gift box 组缝在一起——IDF 只压加权项，0.6 权重的
# 普通 Jaccard 照样被泛词拉高）。候选太少的运行不做过滤。
DF_MAX_RATIO = 0.4
MIN_WORDS_FOR_DF_FILTER = 8


def drop_high_df_tokens(token_sets: list[set[str]]) -> list[set[str]]:
    """剔除运行内出现率 > DF_MAX_RATIO 的泛词（站点级通用停用词自动发现）。

    全被滤空的词回退原集合：它与已过滤质心没有低频词交集时相似度为 0，
    自然落单，不会重新架桥；两个同为回退的同类词（如 "gift box set" 与
    "gift box"）仍能靠原集合互聚。"""
    if len(token_sets) < MIN_WORDS_FOR_DF_FILTER:
        return token_sets
    n = len(token_sets)
    df: Counter = Counter()
    for tokens in token_sets:
        df.update(tokens)
    high_df = {t for t, count in df.items() if count / n > DF_MAX_RATIO}
    if not high_df:
        return token_sets
    dropped = [{t for t in ts if t not in high_df} for ts in token_sets]
    return [f or o for f, o in zip(dropped, token_sets)]


def compute_idf(token_sets: list[set[str]]) -> dict[str, float]:
    """词频越高的词权重越低（"background" 满地都是，区分度低）。"""
    n = len(token_sets)
    if n == 0:
        return {}
    df: Counter = Counter()
    for tokens in token_sets:
        df.update(tokens)
    return {t: math.log(n / count) for t, count in df.items()}


def similarity(a: set[str], b: set[str], idf: dict[str, float]) -> float:
    """0.6×Jaccard + 0.4×IDF 加权 Jaccard。空集返回 0。"""
    if not a or not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    plain = len(a & b) / len(union)
    inter_weight = sum(idf.get(t, 1.0) for t in a & b)
    union_weight = sum(idf.get(t, 1.0) for t in union)
    weighted = inter_weight / union_weight if union_weight else 0.0
    return PLAIN_WEIGHT * plain + IDF_WEIGHT * weighted


def _cluster_label(members_tokens: list[set[str]], idf: dict[str, float],
                   max_words: int = 3) -> str:
    """簇标签 = 出现频次高且 IDF 高的词（既常见于簇内，又能区分簇外）。"""
    freq: Counter = Counter()
    for tokens in members_tokens:
        freq.update(tokens)
    # 频次优先、IDF 打破平局：频次保证标签代表多数成员，IDF 挡掉泛词
    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], -idf.get(kv[0], 0.0)))
    return " ".join(word for word, _ in ranked[:max_words])


def group_topics(texts: list[str], threshold: float = DEFAULT_THRESHOLD) -> list[dict]:
    """把文本列表归成语义主题簇。

    返回按簇大小降序的 [{label, members, size}]，members 保持输入顺序。
    输入为空返回 []。
    """
    if not texts:
        return []
    token_sets = drop_high_df_tokens([tokenize(t) for t in texts])
    idf = compute_idf(token_sets)

    # 每簇维护 token 并集作为质心（贪心分配时与"簇的画像"比，不与单条比）
    groups: list[dict] = []
    for i, tokens in enumerate(token_sets):
        best_idx, best_score = -1, 0.0
        for gi, group in enumerate(groups):
            score = similarity(tokens, group["centroid"], idf)
            if score > best_score:
                best_idx, best_score = gi, score
        if best_idx >= 0 and best_score >= threshold:
            groups[best_idx]["indices"].append(i)
            groups[best_idx]["centroid"] |= tokens
        else:
            groups.append({"indices": [i], "centroid": set(tokens)})

    results = []
    for group in groups:
        members = [texts[i] for i in group["indices"]]
        member_tokens = [token_sets[i] for i in group["indices"]]
        results.append({
            "label": _cluster_label(member_tokens, idf),
            "members": members,
            "size": len(members),
        })
    results.sort(key=lambda g: -g["size"])
    return results
