"""blacklist：运行目录黑名单加载、gap 降级与报告渲染。"""
from pathlib import Path

from keyword_research.pipeline import gap


def _article(article_id="pet-urn-guide",
             title="How to Choose a Wooden Pet Memorial Urn",
             excerpt="", tags=None, keywords=None):
    return {
        "id": article_id, "title": title, "excerpt": excerpt,
        "category": "pet-memorial", "collection": "guides",
        "tags": tags or [], "keywords": keywords or [],
        "path": f"src/content/guides/{article_id}.md",
    }


def _cand(text, **extra):
    return {"text": text, **extra}


def test_load_blacklist_parses_comments_and_case(tmp_path):
    path = tmp_path / "blacklist.txt"
    path.write_text(
        "# 注释行\n\nTattoo  # 行内注释\n  Box Cutter  \n\nOSRS\n",
        encoding="utf-8",
    )
    assert gap.load_blacklist(path) == {"tattoo", "box cutter", "osrs"}


def test_load_blacklist_missing_file_is_empty(tmp_path):
    assert gap.load_blacklist(tmp_path / "nope.txt") == set()


def test_blacklisted_gap_word_degraded_and_counted():
    candidates = [
        _cand("dog memorial tattoo ideas"),
        _cand("wooden keepsake box for ashes"),
    ]
    stats = gap.analyze(candidates, [_article()],
                        blacklist={"tattoo"})

    assert candidates[0]["content_status"] == "blacklisted"
    assert candidates[0]["blacklist_entry"] == "tattoo"
    assert "suggested_collection" not in candidates[0]
    assert candidates[1]["content_status"] == "gap"
    assert stats["gap"] == 1
    assert stats["blacklisted"] == 1


def test_blacklist_phrase_and_plural_tolerance():
    # 词条按原样词序连续匹配 + 单复数容错：box cutter 命中 cutters
    candidates = [_cand("personalized box cutters for gifts")]
    stats = gap.analyze(candidates, [_article()],
                        blacklist={"box cutter"})
    assert candidates[0]["content_status"] == "blacklisted"
    assert stats["blacklisted"] == 1


def test_blacklist_does_not_touch_covered_words():
    # 黑名单只作用于 gap 路径：本就 covered 的词保持 covered
    candidates = [_cand("pet memorial urn tattoo")]
    stats = gap.analyze(candidates, [_article()],
                        blacklist={"tattoo"})
    assert candidates[0]["content_status"] == "covered"
    assert stats["blacklisted"] == 0


def test_ignore_covered_returns_words_as_gap():
    # 整站重写：占位文的泛词标题不再吞掉高价值选题
    candidates = [_cand("pet memorial urns for cats")]
    stats = gap.analyze(candidates, [_article()], ignore_covered=True)

    assert stats["covered"] == 0
    assert stats["gap"] == 1
    assert stats["ignore_covered"] is True
    assert candidates[0]["content_status"] == "gap"
    assert "covered_by" not in candidates[0]


def test_ignore_covered_with_blacklist_combined():
    candidates = [
        _cand("pet memorial urns for cats"),
        _cand("dog memorial tattoo ideas"),
    ]
    stats = gap.analyze(candidates, [_article()],
                        ignore_covered=True, blacklist={"tattoo"})
    assert stats["gap"] == 1
    assert stats["blacklisted"] == 1
    assert candidates[0]["content_status"] == "gap"
    assert candidates[1]["content_status"] == "blacklisted"


def test_render_gap_md_blacklist_section():
    candidates = [
        _cand("wooden keepsake box", content_status="gap",
              suggested_collection="research", intent_tags=[],
              geo_friendly=False, difficulty_label="Measured"),
        _cand("dog memorial tattoo ideas", content_status="blacklisted",
              blacklist_entry="tattoo", intent_tags=[],
              geo_friendly=False, difficulty_label="Measured"),
    ]
    stats = {"articles": 11, "covered": 0, "gap": 1, "blacklisted": 1,
             "ignore_covered": True, "active": True, "topics": []}

    md = gap.render_gap_md("burlnest", candidates, stats)

    assert "已按 blacklist.txt 剔除的噪音词：1 个" in md
    assert "## 已剔除噪音词（blacklist.txt，1）" in md
    assert "dog memorial tattoo ideas（命中 `tattoo`）" in md
    # 噪音词不进 gap 选题段
    assert md.count("dog memorial tattoo ideas") == 1
    assert "--ignore-covered 已忽略现有文章" in md


def test_render_gap_md_ignore_covered_header():
    stats = {"articles": 11, "covered": 0, "gap": 2, "ignore_covered": True,
             "active": True}
    md = gap.render_gap_md("burlnest", [], stats)
    assert "covered（正式文章已承接）" not in md
    assert "--ignore-covered 已忽略现有文章" in md
