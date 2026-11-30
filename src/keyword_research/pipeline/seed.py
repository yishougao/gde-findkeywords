"""pipeline/seed.py — Phase Scope + Discover: derive traceable candidate
keywords from real scraped product data.

不得以泛搜索发现的热门词作为种子词的唯一来源（spec Requirement 1）——所有候选
词都必须能追溯到 detail/{category}-detail.json 里的具体规格值。
"""
from __future__ import annotations

import json
import os
import random
import re
import string
import time
from collections import Counter
from pathlib import Path


def default_scraper_root() -> Path:
    """抓取数据根目录：env SCRAPER_OUTPUT_ROOT 优先（服务器/他机部署时覆盖），
    缺省回退本机 gde-factory 的 product-data-scraper 输出目录。数据源在本工具
    仓库之外，不能像原版那样用 REPO_ROOT 相对推导。"""
    env = os.environ.get("SCRAPER_OUTPUT_ROOT")
    if env:
        return Path(env)
    return Path.home() / "Products" / "gde-factory" / "scripts" / "product-data-scraper" / "output"


# 模块 import 时解析一次；cli.main() 在 load_env_file 之后会再调
# default_scraper_root() 覆盖本属性（.env 里的 SCRAPER_OUTPUT_ROOT 才能生效）。
# 测试直接 monkeypatch 本属性。
SCRAPER_OUTPUT_ROOT = default_scraper_root()

# 真实抓取数据里同一语义维度用了不一致的中/英文 key（见本计划"关键实现事实"第 8
# 条），这里做别名归一化。新增品类时如果发现新的 key 变体，在这里补充别名即可。
CANONICAL_DIMENSIONS = {
    "material": {"材质", "表盒材质", "外部材质", "内层材料", "材料", "Material"},
    "wood_type": {"木材种类"},
    "craft": {"印刷工艺", "Logo印刷", "印刷", "Printing"},
    "service": {"服务", "OEM/ODM", "贴牌/ODM", "贴牌.ODM", "Service"},
    "delivery": {"交货时间", "提前期", "Lead time", "DELIVERY TIME", "Delivery time"},
    "moq": {"最小起订量", "MOQ"},
}
TOP_N = 3
MODIFIERS = ["wholesale", "manufacturer", "supplier", "OEM", "custom", "bulk order"]
MAX_CANDIDATES = 200

# ── 可选扩词变体（Phase 1&2，默认关闭——不改变既有行为）──────────────
# 意图修饰词模板：拼在种子词后作为 suggest 查询（联想结果会自动纠形，
# 如 "watch box how to" → "how to make wooden watch box"）。
INTENT_TEMPLATES = ["free", "online", "how to", "vs", "without watermark"]
# 变体查询只作用于 top-N 高频候选：90 词 × 26 字母会把请求量放大数千，
# 低频词不值这个成本。opt-in 功能（CLI --alphabet-soup / --intent-templates）。
VARIANT_TOP_N = 20
# 批量变体请求间的随机休眠（防风控）；仅变体查询触发，基础查询保持原速。
VARIANT_SLEEP_RANGE = (0.3, 1.0)


class SeedDataMissingError(Exception):
    """品类没有对应的 detail/{category}-detail.json（spec Requirement 1 场景二）。"""


def detail_path(shop: str, category: str) -> Path:
    """{category}-detail.json 是首选命名（未来生产数据可能沿用），但仓库里
    git 实际跟踪的是不带 -detail 后缀的 {category}.json（-detail.json 只在
    个别本机存在，未提交）——两种文件名都要能读到，不假设某一种一定存在。"""
    preferred = SCRAPER_OUTPUT_ROOT / shop / "detail" / f"{category}-detail.json"
    if preferred.exists():
        return preferred
    return SCRAPER_OUTPUT_ROOT / shop / "detail" / f"{category}.json"


def load_category_records(shop: str, category: str) -> list[dict]:
    path = detail_path(shop, category)
    if not path.exists():
        raise SeedDataMissingError(
            f"no scraped data source for shop={shop!r} category={category!r} "
            f"(expected {path})"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def category_label(records: list[dict]) -> str:
    for rec in records:
        label = rec.get("categoryLabel")
        if label:
            return label
    return ""


def aggregate_dimensions(records: list[dict]) -> dict[str, Counter]:
    """Return {dimension: Counter(value -> occurrence_count)}."""
    counters = {dim: Counter() for dim in CANONICAL_DIMENSIONS}
    for rec in records:
        for spec in rec.get("specifications", []):
            key, value = spec.get("key"), spec.get("value")
            if not key or not value:
                continue
            for dim, aliases in CANONICAL_DIMENSIONS.items():
                if key in aliases:
                    counters[dim][value] += 1
    return counters


def _normalize_dimension_value(dimension: str, value: str) -> str:
    if dimension == "moq":
        match = re.search(r"\d+", value)
        if match:
            return f"{match.group()}pcs moq"
    return value


def generate_seed_candidates(
    category_text: str,
    dimension_counters: dict[str, Counter],
    modifiers: list[str] = MODIFIERS,
    top_n: int = TOP_N,
    max_candidates: int = MAX_CANDIDATES,
) -> list[dict]:
    base = category_text.strip().lower()
    candidates = []
    for dimension, counter in dimension_counters.items():
        for value, count in counter.most_common(top_n):
            normalized = _normalize_dimension_value(dimension, value)
            for modifier in modifiers:
                candidates.append({
                    "text": f"{base} {normalized} {modifier}".strip(),
                    "category": base,
                    "source_dimension": dimension,
                    "source_value": value,
                    "occurrence_count": count,
                    "modifier": modifier,
                    "is_expansion": False,
                })

    # 去重：同一文本可能来自不同维度（如 material/wood_type 的 Top-1 都是"木
    # 材"），保留 occurrence_count 更高的来源。
    deduped: dict[str, dict] = {}
    for cand in candidates:
        key = cand["text"].lower()
        if key not in deduped or cand["occurrence_count"] > deduped[key]["occurrence_count"]:
            deduped[key] = cand

    # 超过上限时优先保留高频属性组合。
    ordered = sorted(deduped.values(), key=lambda c: -c["occurrence_count"])
    return ordered[:max_candidates]


def expand_with_suggestions(
    candidates: list[dict],
    suggest_fn,
    max_candidates: int = MAX_CANDIDATES,
    alphabet_soup: bool = False,
    intent_templates: tuple[str, ...] | list[str] = (),
    sleep_range: tuple[float, float] | None = None,
    variant_top_n: int = VARIANT_TOP_N,
) -> list[dict]:
    """对每个种子词调用 suggest_fn(query) 做自动补全扩展，合并去重。

    suggest_fn 失败（抛异常）时该候选词的自动补全变体缺失，但不影响其余候选
    词，也不影响原始候选词池——不阻塞后续阶段（design doc §自动补全扩展）。

    可选变体（默认全关 = 行为与旧版逐字一致）：
    - alphabet_soup：对前 variant_top_n 个高频候选追加 '<text> a' ..
      '<text> z' 作为额外 suggest 查询；
    - intent_templates：对同一批候选追加 '<text> <template>' 查询
      （联想结果会自动纠形）；
    - sleep_range：变体查询批量发出时，每次 suggest_fn 调用后随机休眠
      uniform(*sleep_range) 秒防风控（基础查询同样计数——统一节奏，
      且 cli 的 suggest_fn 内部固定休眠仍然生效）。

    扩展后重新套用 max_candidates 上限（design doc Global Constraint：候选词
    笛卡尔积总量单次运行不超过 200 条），优先保留高频组合，同一策略见
    generate_seed_candidates。
    """
    expanded = list(candidates)
    seen = {c["text"].lower() for c in candidates}

    # 查询清单：(查询文本, 父候选)。默认只有基础查询（与旧版顺序一致）。
    queries: list[tuple[str, dict]] = []
    for idx, parent in enumerate(candidates):
        queries.append((parent["text"], parent))
        if idx >= variant_top_n:
            continue
        if alphabet_soup:
            for ch in string.ascii_lowercase:
                queries.append((f"{parent['text']} {ch}", parent))
        for template in intent_templates:
            queries.append((f"{parent['text']} {template}", parent))

    for i, (query, parent) in enumerate(queries):
        try:
            result = suggest_fn(query)
            suggestions = result.get("suggestions", []) if isinstance(result, dict) else []
        except Exception:
            suggestions = []
        for text in suggestions:
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            expanded.append({
                "text": text,
                "category": parent["category"],
                "source_dimension": parent["source_dimension"],
                "source_value": parent["source_value"],
                "occurrence_count": parent["occurrence_count"],
                "modifier": None,
                "is_expansion": True,
            })
        if sleep_range and i < len(queries) - 1:
            time.sleep(random.uniform(*sleep_range))
    ordered = sorted(expanded, key=lambda c: -c["occurrence_count"])
    return ordered[:max_candidates]
