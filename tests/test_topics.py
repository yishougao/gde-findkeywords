"""语义主题聚合：相似度、贪心质心（防单链）、标签可读性。"""
from keyword_research.pipeline import topics
from keyword_research.pipeline.textnorm import tokenize


def test_tokenize_is_shared_with_gap():
    # 分词口径单一出处：topics 与 gap 必须用同一份（否则两阶段数字不可比）
    from keyword_research.pipeline import gap
    assert gap.tokenize is topics.tokenize
    assert gap.tokenize is tokenize


def test_grouping_similar_texts_together():
    # 第 4/5 条必须真的共享 token（compressor 与 compress 是不同词，不共享）
    texts = [
        "how to make a transparent png",
        "transparent png for stickers",
        "make png transparent background",
        "compress image for email",
        "image compression quality",
    ]
    groups = topics.group_topics(texts)

    sizes = sorted(g["size"] for g in groups)
    assert sizes == [2, 3]  # 三个 png 相关 + 两个压缩相关
    png_group = next(g for g in groups if g["size"] == 3)
    assert "png" in png_group["label"] or "transparent" in png_group["label"]


def test_dissimilar_texts_stay_separate():
    groups = topics.group_topics(["passport photo size", "webp compression ratio"])
    assert len(groups) == 2


def test_single_link_chaining_does_not_bridge_topics():
    # A~B、B~C 但 A!~C（三方两两相似度：a-b=0.359, b-c=0.359, a-c=0）。
    # 纯单链合并会把三者缝成一簇；贪心质心按"与簇画像比"，c 对 {a,b} 画像
    # 只有 0.285，低于本用例的 0.32 阈值 → c 自成一簇，A 不被链条拽进来。
    a = "transparent png sticker"
    b = "transparent png photo quality"
    c = "photo quality compression"
    groups = topics.group_topics([a, b, c], threshold=0.32)

    assert len(groups) == 2
    ab_group = next(g for g in groups if a in g["members"])
    c_group = next(g for g in groups if c in g["members"])
    assert b in ab_group["members"]  # 桥接项归入先到的簇
    assert a not in c_group["members"]  # A 绝不能被链条拽进 C 组


def test_empty_input_returns_empty():
    assert topics.group_topics([]) == []


def test_results_sorted_by_size_and_label_is_words():
    texts = ["webp lossless quality", "webp lossless compression",
             "webp lossless format", "id photo white background"]
    groups = topics.group_topics(texts)

    assert groups[0]["size"] >= groups[-1]["size"]
    assert groups[0]["label"].split()  # 标签是词，不是空串
    assert all(isinstance(g["members"], list) for g in groups)


def test_gap_analysis_attaches_topic_and_stats(monkeypatch):
    # 端到端：gap.analyze 给每个 gap 词标 topic，stats 带 topics 列表
    from keyword_research.pipeline import gap

    articles = [{"id": "a1", "title": "How to get a white background",
                 "excerpt": "", "category": "White Background",
                 "tags": [], "keywords": []}]
    candidates = [
        {"text": "how to get a white background"},          # covered
        {"text": "transparent png for stickers"},           # gap
        {"text": "make a transparent png sticker"},         # gap，同主题
        {"text": "compress image for email"},               # gap，另一主题
    ]
    stats = gap.analyze(candidates, articles)

    assert stats["active"] is True
    assert stats["covered"] == 1
    assert stats["gap"] == 3
    assert len(stats["topics"]) >= 2
    # 每个 gap 词都有 topic 字段，covered 词不标（不需要选题分组）
    assert all("topic" in c for c in candidates if c["content_status"] == "gap")
    assert "topic" not in candidates[0]
    # 同主题的两个词 topic 相同
    assert candidates[1]["topic"] == candidates[2]["topic"]
    assert candidates[1]["topic"] != candidates[3]["topic"]


def test_render_gap_md_has_topic_section_and_opportunity(monkeypatch):
    from keyword_research.pipeline import gap, opportunity

    articles = [{"id": "a1", "title": "unrelated title here",
                 "excerpt": "", "category": "X", "tags": [], "keywords": []}]
    candidates = [
        {"text": "transparent png sticker making", "intent_tags": ["MOFU"],
         "geo_friendly": False, "difficulty_label": "Measured",
         "signals": {"firecrawl": {"competitor_domain_count": 1}}},
        {"text": "transparent png for avatars", "intent_tags": [],
         "geo_friendly": False, "difficulty_label": "Estimated"},
    ]
    opportunity.score_all(candidates)
    stats = gap.analyze(candidates, articles)

    md = gap.render_gap_md("shedbg", candidates, stats)

    assert "## 选题主题" in md
    assert "NOT_SCORED" in md          # Estimated 词如实标 NOT_SCORED
    assert "opp: 1.5" in md or "opp: " in md  # Measured 词出数字
    assert "## covered" not in md      # 本例无 covered


def test_drop_high_df_tokens_removes_omnipresent_words():
    # 10 条里 "box"/"cat" 出现 8 次（80% > 40%）→ 被滤掉；低频词保留
    token_sets = ([{"box", "cat", f"urn{i}"} for i in range(8)]
                  + [{"zebra", "yacht"}] * 2)
    dropped = topics.drop_high_df_tokens(token_sets)
    assert all("box" not in ts and "cat" not in ts for ts in dropped[:8])
    assert dropped[0] == {"urn0"}
    assert dropped[8] == {"zebra", "yacht"}


def test_drop_high_df_tokens_skips_small_runs():
    # 小样本不做 DF 过滤（8 条以下），口径不因词少而漂移
    token_sets = [{"box", "cat"}] * 5
    assert topics.drop_high_df_tokens(token_sets) is token_sets


def test_group_topics_not_bridged_by_high_df_word():
    # "gift" 出现率 80%：不过滤时两组会因它缝在一起（burlnest 实测串味），
    # 过滤后 A=cat urn、B=gift box、C=zebra 各自成组
    texts = (["gift cat urn"] * 4 + ["gift box set"] * 4
             + ["zebra yacht"] * 2)
    groups = topics.group_topics(texts)

    for g in groups:
        members = set(g["members"])
        assert not ({"gift cat urn"} <= members
                    and {"gift box set"} <= members), g
    assert len(groups) == 3

