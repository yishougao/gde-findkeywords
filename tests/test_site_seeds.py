"""site_seeds 适配器测试：夹具站点（tmp_path）锁解析行为 + 一个对 bg-remover
真实仓库的集成测试（本机有该仓库才跑，CI/fresh clone 自动跳过）。"""
from pathlib import Path

import pytest

from keyword_research.pipeline import site_seeds

FIXTURE_PAGES = '''---
import Base from '../layouts/Base.astro';
---
<Base
  title="Instant white background."
  description="E-commerce and studio ready. Automatic subject isolation in your browser."
>
</Base>
'''

FIXTURE_SECONDSCREEN = '''---
const CONTENT = {
  home: {
    steps: [
      { title: 'Drop a photo', body: '...' },
    ],
    useCases: [
      'Product photos for online listings',
      'Stickers, avatars, and profile pictures',
    ],
    faq: [
      { q: 'Is this background remover really free?', a: 'Yes.' },
      { q: 'Do my photos get uploaded to a server?', a: 'No.' },
    ],
  },
  'white-bg': {
    steps: [
      { title: 'Drop the product photo', body: '...' },
    ],
    useCases: [
      'Product listings for online marketplaces',
    ],
    faq: [
      { q: 'Why do product photos need a white background?', a: '...' },
    ],
  },
};
---
'''

FIXTURE_LLMS = '''# ShedBG

ShedBG is a free background-removal and image tool site.

## Pages

- `/` — Home: remove image backgrounds, default transparent backdrop, PNG export default
- `/white-background` — cutout with a white backdrop, JPEG export default, for product/e-commerce photos
'''

FIXTURE_ARTICLE = '''---
id: how-to-white-background
title: "How to get a white background on a product photo"
excerpt: "A four-step walkthrough: drop in a photo, check the cutout, pick JPEG."
category: "White Background"
tags:
  - ecommerce
  - product photos
seo:
  title: "SEO title here"
  keywords:
    - white background
    - product photo
publishDate: "2026-10-12"
author: "ShedBG Guides"
---

Body text ignored by the parser.
'''


@pytest.fixture
def fixture_site(tmp_path: Path) -> Path:
    (tmp_path / "src" / "pages").mkdir(parents=True)
    (tmp_path / "src" / "pages" / "white-background.astro").write_text(
        FIXTURE_PAGES, encoding="utf-8")
    (tmp_path / "src" / "components").mkdir(parents=True)
    (tmp_path / "src" / "components" / "SecondScreen.astro").write_text(
        FIXTURE_SECONDSCREEN, encoding="utf-8")
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "llms.txt").write_text(FIXTURE_LLMS, encoding="utf-8")
    (tmp_path / "src" / "content" / "guides").mkdir(parents=True)
    (tmp_path / "src" / "content" / "guides" / "how-to-white-background.md").write_text(
        FIXTURE_ARTICLE, encoding="utf-8")
    return tmp_path


def test_extract_page_copy_reads_title_and_first_sentence(fixture_site):
    seeds = site_seeds.extract_page_copy(fixture_site)
    assert len(seeds) == 2
    assert seeds[0]["text"] == "Instant white background"
    # 描述取第一句，不是整段两句话
    assert seeds[1]["text"] == "E-commerce and studio ready"
    assert seeds[0]["category"] == "white-background"
    assert seeds[0]["source_file"] == "src/pages/white-background.astro"


def test_extract_secondscreen_maps_route_ids_to_slugs(fixture_site):
    seeds = site_seeds.extract_secondscreen(fixture_site)
    texts = {s["text"] for s in seeds}
    # FAQ 问句保留问号（geo_friendly 判定依赖）
    assert "Is this background remover really free?" in texts
    assert "Why do product photos need a white background?" in texts
    assert "Drop a photo" in texts
    assert "Product photos for online listings" in texts
    # 'white-bg' RouteId 映射到 white-background slug
    white = next(s for s in seeds if s["text"].startswith("Why do product"))
    assert white["category"] == "white-background"


def test_extract_llms_parses_page_lines(fixture_site):
    seeds = site_seeds.extract_llms(fixture_site)
    assert len(seeds) == 2
    assert seeds[0]["category"] == "index"
    assert seeds[1]["category"] == "white-background"
    assert seeds[1]["text"].startswith("cutout with a white backdrop")


def test_parse_frontmatter_scalars_arrays_and_nested(fixture_site):
    article = site_seeds.load_articles(fixture_site)[0]
    assert article["id"] == "how-to-white-background"
    assert article["title"] == "How to get a white background on a product photo"
    assert article["collection"] == "guides"
    assert article["tags"] == ["ecommerce", "product photos"]
    assert article["keywords"] == ["white background", "product photo"]
    assert article["path"] == "src/content/guides/how-to-white-background.md"


def test_parse_frontmatter_handles_cover_block_and_returns_to_top_level():
    # cover: 是嵌套 dict（无数组），其后的顶层标量必须回归 data 而不是留在
    # cover 块里——这是缩进栈最容易写错的回归点。
    text = '''---
title: "T"
cover:
  src: https://media.shedbg.app/x.jpg
  alt: "A"
category: "C"
---
'''
    front = site_seeds.parse_frontmatter(text)
    assert front["title"] == "T"
    assert front["cover"] == {"src": "https://media.shedbg.app/x.jpg", "alt": "A"}
    assert front["category"] == "C"


def test_load_seeds_dedupes_by_text_and_labels_from_llms(fixture_site):
    label, seeds = site_seeds.load_seeds(fixture_site, "fallback")
    assert label == "ShedBG"  # llms.txt 首行标题优先于运行级 category
    texts = [s["text"].lower() for s in seeds]
    assert len(texts) == len(set(texts))  # 文本级去重
    # 权重排序：page_title(10) 在最前
    assert seeds[0]["occurrence_count"] == 10


def test_coverage_docs_covers_page_copy_and_faq(fixture_site):
    # 工具页文案作为 gap 的「站内已有内容」比对文档：FAQ 不再被误判成 gap
    docs = site_seeds.coverage_docs(fixture_site)
    ids = [d["id"] for d in docs]
    assert "page_title:white-background" in ids
    assert "page_description:white-background" in ids
    assert "faq:index" in ids  # ROUTE_TO_SLUG: home → index
    assert "llms_page:index" in ids
    # 同页多条 FAQ 加 #序号，id 不重复
    assert len(ids) == len(set(ids))
    titles = {d["title"] for d in docs}
    assert "Is this background remover really free?" in titles
    assert all(d["excerpt"] == "" for d in docs)


def test_coverage_docs_missing_site_returns_empty(tmp_path):
    assert site_seeds.coverage_docs(tmp_path / "absent") == []


def test_load_seeds_missing_site_raises(tmp_path):
    with pytest.raises(site_seeds.SiteSeedsMissingError, match="no seed sources"):
        site_seeds.load_seeds(tmp_path, "x")


def test_load_seeds_nonexistent_root_raises(tmp_path):
    with pytest.raises(site_seeds.SiteSeedsMissingError, match="not a directory"):
        site_seeds.load_seeds(tmp_path / "nope", "x")


BG_REMOVER = Path.home() / "Products" / "bg-remover"


@pytest.mark.skipif(
    not (BG_REMOVER / "src" / "components" / "SecondScreen.astro").exists(),
    reason="bg-remover 仓库不在本机",
)
def test_load_real_bg_remover_site():
    """真实站点集成：种子必须覆盖五个工具页与 FAQ，且全部可追溯到具体文件。"""
    label, seeds = site_seeds.load_seeds(BG_REMOVER, "shedbg")
    assert label == "ShedBG"
    categories = {s["category"] for s in seeds}
    assert {"index", "white-background", "id-photo-background",
            "transparent-png", "compress-image"} <= categories
    # FAQ 问句在（GEO 友好种子的主力）
    assert any(s["text"].endswith("?") for s in seeds)
    # 每条种子可追溯（spec Requirement 1）
    assert all(s.get("source_file") for s in seeds)
    # 文章 frontmatter 不进种子（src/content 只做 covered 查重，见 load_seeds）
    assert not any(s.get("source_file", "").startswith("src/content/")
                   for s in seeds)


def test_load_seeds_excludes_article_material(fixture_site):
    # 文章标题/摘要不做候选（长句打分烧 SERP、进 gap 是垃圾选题）——
    # src/content 只服务 gap 阶段的 covered 查重
    label, seeds = site_seeds.load_seeds(fixture_site, "shedbg")
    assert seeds
    assert all(not s["source_file"].startswith("src/content/")
               for s in seeds)
