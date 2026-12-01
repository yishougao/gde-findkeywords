"""blacklist：运行目录黑名单加载、打分前上游剔除与报告留档。

设计（2026-12 优化）：过滤点在扩词后、打分前（cli 用 split_blacklist 接线）——
被拉黑的词不烧 SERP、不进 clusters/competitor-signals/candidates.json，
名单只在 gap.md 文末留档（stats.blacklisted_words）。
"""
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


def test_split_blacklist_removes_noise_and_keeps_rest():
    noise = _cand("dog memorial tattoo ideas")
    keep = _cand("wooden keepsake box for ashes")
    kept, removed = gap.split_blacklist(
        [noise, keep], {"tattoo"})

    assert kept == [keep]
    assert removed == [(noise, "tattoo")]


def test_split_blacklist_phrase_and_plural_tolerance():
    # 词条按原样词序连续匹配 + 单复数容错：box cutter 命中 cutters
    noise = _cand("personalized box cutters for gifts")
    kept, removed = gap.split_blacklist([noise], {"box cutter"})
    assert kept == []
    assert removed[0][1] == "box cutter"


def test_split_blacklist_empty_blacklist_is_passthrough():
    cands = [_cand("anything")]
    kept, removed = gap.split_blacklist(cands, set())
    assert kept is cands
    assert removed == []


def test_ignore_covered_returns_words_as_gap():
    # 整站重写：占位文的泛词标题不再吞掉高价值选题
    candidates = [_cand("pet memorial urns for cats")]
    stats = gap.analyze(candidates, [_article()], ignore_covered=True)

    assert stats["covered"] == 0
    assert stats["gap"] == 1
    assert stats["ignore_covered"] is True
    assert candidates[0]["content_status"] == "gap"
    assert "covered_by" not in candidates[0]


def test_render_gap_md_blacklist_section():
    # 剔除名单经 stats.blacklisted_words 传入（词已不在 candidates 里）
    candidates = [
        _cand("wooden keepsake box", content_status="gap",
              suggested_collection="research", intent_tags=[],
              geo_friendly=False, difficulty_label="Measured"),
    ]
    stats = {"articles": 11, "covered": 0, "gap": 1, "blacklisted": 1,
             "blacklisted_words": [
                 {"text": "dog memorial tattoo ideas", "entry": "tattoo"},
             ],
             "ignore_covered": True, "active": True, "topics": []}

    md = gap.render_gap_md("burlnest", candidates, stats)

    assert "已按 blacklist.txt 剔除的噪音词：1 个" in md
    assert "## 已剔除噪音词（blacklist.txt，1）" in md
    assert "dog memorial tattoo ideas（命中 `tattoo`）" in md
    # 名单只在文末出现一次，不混进选题段
    assert md.count("dog memorial tattoo ideas") == 1


def test_render_gap_md_ignore_covered_header():
    stats = {"articles": 11, "covered": 0, "gap": 2, "ignore_covered": True,
             "active": True}
    md = gap.render_gap_md("burlnest", [], stats)
    assert "covered（正式文章已承接）" not in md
    assert "--ignore-covered 已忽略现有文章" in md
