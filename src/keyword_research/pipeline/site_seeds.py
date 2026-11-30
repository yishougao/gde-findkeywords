"""pipeline/site_seeds.py — 站点页面种子适配器（相对 seed.py 的
product-specs 适配器，服务 bg-remover 这类无抓取数据的站点）。

追溯纪律（spec Requirement 1 在本适配器下的落法）：每个种子必须能追溯到站点
仓库里的具体文件与位置——工具页 title/description、SecondScreen 的 FAQ/步骤/
用例文案、llms.txt 页面描述、博客文章 frontmatter。站点没有这些文件时该来源
跳过；一个种子都拿不到才报 SiteSeedsMissingError（对应 CLI 退出码 1）。

解析策略：全部用正则对源文件做文本提取，不 import 站点代码（站点是 Astro，
依赖它的构建链会让本工具绑死对方运行时）。SecondScreen.astro 的 CONTENT 对象
格式由站点约定「文案集中在该组件」保证稳定，解析失败会表现为种子变少而不是
崩溃——测试用夹具文件锁住解析行为。
"""
from __future__ import annotations

import re
from pathlib import Path

# src/routes.ts 的 RouteId ↔ src/pages 文件名（两个命名体系不机械对应，
# 如 white-bg ↔ white-background.astro，只能显式映射）。站点改路由时同步这里。
ROUTE_TO_SLUG = {
    "home": "index",
    "white-bg": "white-background",
    "id-photo": "id-photo-background",
    "transparent-png": "transparent-png",
    "compress": "compress-image",
}

# 种子权重：进入 expand 阶段前按 occurrence_count 排序截断（MAX_CANDIDATES），
# 权重决定站点文案多时优先保留哪些——页面标题与文章标题是搜索词形态最好的。
WEIGHTS = {
    "page_title": 10,
    "article_title": 8,
    "page_description": 6,
    "llms_page": 6,
    "faq": 5,
    "step_title": 4,
    "use_case": 3,
    "article_excerpt": 2,
}

# 页面描述取第一句：整段两句话对 Autocomplete 不是有效种子（补不出短语）。
_FIRST_SENTENCE = re.compile(r"^(.+?[.!?])(\s|$)")


class SiteSeedsMissingError(Exception):
    """站点根目录下一个可用种子来源都没找到。"""


def _clean_phrase(text: str) -> str:
    """去掉首尾空白与句末标点；问号保留——classify 的 geo_friendly 判定靠它。"""
    return text.strip().rstrip(".;,:")


def _first_sentence(text: str) -> str:
    match = _FIRST_SENTENCE.match(text.strip())
    return _clean_phrase(match.group(1) if match else text)


def _seed(text: str, category: str, dimension: str, value: str,
          weight_key: str, source_file: str) -> dict | None:
    text = _clean_phrase(text)
    if not text:
        return None
    return {
        "text": text,
        "category": category,
        "source_dimension": dimension,
        "source_value": value,
        "occurrence_count": WEIGHTS[weight_key],
        "modifier": None,
        "is_expansion": False,
        "source_file": source_file,
    }


def extract_page_copy(site_root: Path) -> list[dict]:
    """src/pages/*.astro 顶层页面的 title / description（每页各一条种子）。"""
    pages_dir = site_root / "src" / "pages"
    if not pages_dir.is_dir():
        return []
    seeds = []
    for path in sorted(pages_dir.glob("*.astro")):
        text = path.read_text(encoding="utf-8")
        rel = f"src/pages/{path.name}"
        slug = "index" if path.stem == "index" else path.stem
        title = re.search(r'^\s*title="([^"]*)"', text, re.M)
        description = re.search(r'^\s*description="([^"]*)"', text, re.M)
        if title:
            item = _seed(title.group(1), slug, "page_title", slug,
                         "page_title", rel)
            if item:
                seeds.append(item)
        if description:
            item = _seed(_first_sentence(description.group(1)), slug,
                         "page_description", slug, "page_description", rel)
            if item:
                seeds.append(item)
    return seeds


def extract_secondscreen(site_root: Path) -> list[dict]:
    """src/components/SecondScreen.astro 的 CONTENT：每页 FAQ 问句、步骤标题、
    用例短语。块按 2 空格缩进的顶层键切分（home / 'white-bg' / ...）。"""
    path = site_root / "src" / "components" / "SecondScreen.astro"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    rel = "src/components/SecondScreen.astro"

    seeds = []
    block_re = re.compile(r"^  '?([a-z-]+)'?: \{$", re.M)
    blocks = list(block_re.finditer(text))
    for i, match in enumerate(blocks):
        route_id = match.group(1)
        slug = ROUTE_TO_SLUG.get(route_id, route_id)
        end = blocks[i + 1].start() if i + 1 < len(blocks) else len(text)
        block = text[match.end():end]

        for q in re.findall(r"q: '([^']+)'", block):
            item = _seed(q, slug, "faq", slug, "faq", rel)
            if item:
                seeds.append(item)
        for title in re.findall(r"title: '([^']+)'", block):
            item = _seed(title, slug, "step_title", slug, "step_title", rel)
            if item:
                seeds.append(item)
        use_cases = re.search(r"useCases: \[(.*?)\n    \]", block, re.S)
        if use_cases:
            for phrase in re.findall(r"'([^']+)'", use_cases.group(1)):
                item = _seed(phrase, slug, "use_case", slug, "use_case", rel)
                if item:
                    seeds.append(item)
    return seeds


def extract_llms(site_root: Path) -> list[dict]:
    """public/llms.txt 的页面行：`- /slug — 描述`。"""
    path = site_root / "public" / "llms.txt"
    if not path.is_file():
        return []
    seeds = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^- `(/[^`]*)` — (.+)$", line)
        if not match:
            continue
        route, description = match.group(1), match.group(2)
        slug = "index" if route == "/" else route.strip("/")
        item = _seed(_first_sentence(description), slug, "llms_page", slug,
                     "llms_page", "public/llms.txt")
        if item:
            seeds.append(item)
    return seeds


def parse_frontmatter(text: str) -> dict:
    """解析 md frontmatter 的够用子集：顶层标量、顶层数组、嵌套一层的数组
    （seo.keywords 这类）。不用 PyYAML——本工具运行时零第三方依赖，且只读
    自己站点的 frontmatter，字段集合由 content.schema.yaml 约束稳定。

    实现按缩进维护容器栈：`key: value` 归栈顶容器，`key:`（无值）压栈一个占位
    dict（首次见到 `- ` 数组项时原地转数组），数组项归最近一个缩进更浅的 pending。"""
    match = re.match(r"^---\r?\n(.*?)\r?\n---", text, re.S)
    if not match:
        return {}
    data: dict = {}
    stack: list[tuple[int, dict]] = [(0, data)]      # (缩进, 容器)
    pending: list[tuple[int, dict, str]] = []        # (key缩进, 所属容器, key)
    for raw in match.group(1).splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else data
        if line.startswith("- "):
            # 数组项归属最近一个 key 缩进比它浅的 pending（数组项总比 key 多缩进）
            while pending and pending[-1][0] >= indent:
                pending.pop()
            if not pending:
                continue
            _, owner, key = pending[-1]
            if owner.get(key) == {}:
                owner[key] = []  # 无值 key 首次见到数组项，从占位 dict 转数组
            if isinstance(owner[key], list):
                owner[key].append(_unquote(line[2:].strip()))
            continue
        kv = re.match(r"^([A-Za-z_][\w.-]*):\s*(.*)$", line)
        if not kv:
            continue
        key, value = kv.group(1), kv.group(2).strip()
        if value:
            parent[key] = _unquote(value)
            while pending and pending[-1][0] >= indent:
                pending.pop()
        else:
            parent[key] = {}
            stack.append((indent, parent[key]))
            pending.append((indent, parent, key))
    return data


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def load_articles(site_root: Path) -> list[dict]:
    """src/content/<collection>/*.md 的 frontmatter 摘要。

    返回字段同时服务两个消费方：本模块的 article 种子，和 gap 阶段的
    covered/gap 比对（gap.py 直接复用本函数，不另写一套 frontmatter 解析）。"""
    content_dir = site_root / "src" / "content"
    if not content_dir.is_dir():
        return []
    articles = []
    for path in sorted(content_dir.glob("*/*.md")):
        front = parse_frontmatter(path.read_text(encoding="utf-8"))
        if not front.get("title"):
            continue
        articles.append({
            "id": front.get("id") or path.stem,
            "title": front["title"],
            "excerpt": front.get("excerpt", ""),
            "category": front.get("category", ""),
            "collection": path.parent.name,
            "tags": front.get("tags") if isinstance(front.get("tags"), list) else [],
            "keywords": self_keywords(front),
            "path": f"src/content/{path.parent.name}/{path.name}",
        })
    return articles


def self_keywords(front: dict) -> list[str]:
    seo = front.get("seo")
    if isinstance(seo, dict) and isinstance(seo.get("keywords"), list):
        return seo["keywords"]
    return []


def article_seeds(articles: list[dict]) -> list[dict]:
    """文章标题与摘要作为种子；category 统一 'blog'，cluster 按 collection 分。"""
    seeds = []
    for article in articles:
        collection = article["collection"]
        item = _seed(article["title"], "blog", collection, collection,
                     "article_title", article["path"])
        if item:
            seeds.append(item)
        if article["excerpt"]:
            item = _seed(_first_sentence(article["excerpt"]), "blog",
                         collection, collection, "article_excerpt",
                         article["path"])
            if item:
                seeds.append(item)
    return seeds


def coverage_docs(site_root: Path) -> list[dict]:
    """工具页文案（页面标题/描述、FAQ/步骤/用例、llms 页面行）作为 gap 阶段的
    「站内已有内容」比对文档。

    与文章（load_articles）分开返回：gap 报告需要区分「已有文章承接」与
    「工具页已有」两类覆盖来源。FAQ 在工具页上已经回答过的问题不能再标成
    gap 推荐去写新文章（bg-remover 实测误判：页面 FAQ 被推进 gap 列表）。
    id 形如 faq:home / page_title:white-background，同页多条加 #序号，
    报告的 covered_by 直接展示。
    """
    site_root = Path(site_root)
    seeds = []
    seeds.extend(extract_page_copy(site_root))
    seeds.extend(extract_secondscreen(site_root))
    seeds.extend(extract_llms(site_root))
    docs = []
    seen: dict[str, int] = {}
    for item in seeds:
        base = f"{item['source_dimension']}:{item['category']}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        doc_id = base if n == 0 else f"{base}#{n + 1}"
        docs.append({
            "id": doc_id, "title": item["text"], "excerpt": "",
            "category": "", "collection": "", "tags": [], "keywords": [],
        })
    return docs


def load_seeds(site_root: Path, category: str) -> tuple[str, list[dict]]:
    """站点全部种子来源的汇总入口。返回 (label, candidates)。

    label 用于 score_category_context 的品类关注度查询：优先 llms.txt 首行
    标题（站点名），拿不到用运行级 category 兜底。
    """
    site_root = Path(site_root)
    if not site_root.is_dir():
        raise SiteSeedsMissingError(f"site root is not a directory: {site_root}")

    seeds: list[dict] = []
    seeds.extend(extract_page_copy(site_root))
    seeds.extend(extract_secondscreen(site_root))
    seeds.extend(extract_llms(site_root))
    seeds.extend(article_seeds(load_articles(site_root)))
    if not seeds:
        raise SiteSeedsMissingError(
            f"no seed sources found under {site_root} "
            "(expected src/pages/*.astro, src/components/SecondScreen.astro, "
            "public/llms.txt, or src/content/*/*.md)"
        )

    # 文本级去重（保留权重更高的来源）：同一句可能同时出现在 FAQ 与 llms 描述。
    deduped: dict[str, dict] = {}
    for item in seeds:
        key = item["text"].lower()
        if key not in deduped or item["occurrence_count"] > deduped[key]["occurrence_count"]:
            deduped[key] = item
    ordered = sorted(deduped.values(), key=lambda c: -c["occurrence_count"])

    label = category
    llms = site_root / "public" / "llms.txt"
    if llms.is_file():
        heading = re.search(r"^# (.+)$", llms.read_text(encoding="utf-8"), re.M)
        if heading:
            label = heading.group(1).strip()
    return label, ordered
