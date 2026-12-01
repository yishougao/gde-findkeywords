"""consumer profile（site-pages 种子源的默认信号集）与 cluster label 分支。"""
from keyword_research.pipeline.classify import PROFILES, classify_candidate
from keyword_research.pipeline.cluster import cluster_candidates


def test_consumer_bofu_signals_hit_tool_site_words():
    # 原版 B2B 信号（wholesale/OEM）对消费端工具站一个词都标不上
    cand = classify_candidate({"text": "free online background remover no watermark"},
                              profile="consumer")
    assert "BOFU" in cand["intent_tags"]


def test_consumer_mofu_signals_include_why_and_compare():
    cand = classify_candidate({"text": "why does my jpeg have a background"},
                              profile="consumer")
    assert "MOFU" in cand["intent_tags"]
    assert cand["geo_friendly"] is True  # why 开头 + 口语问句形态


def test_b2b_profile_default_unchanged():
    # 默认参数必须还是 b2b——product-specs 的既有行为不能被新 profile 悄悄改掉
    cand = classify_candidate({"text": "wooden watch box wholesale supplier"})
    assert "BOFU" in cand["intent_tags"]
    # consumer 信号词不该混进 b2b 集
    assert "free" not in PROFILES["b2b"]["bofu"]


def test_geo_starts_cover_consumer_question_forms():
    cand = classify_candidate({"text": "can i use this photo for an official application"},
                              profile="consumer")
    assert cand["geo_friendly"] is True


def test_expansion_gets_surface_intent_tags():
    # Autocomplete 扩展词没有 modifier 信号、profile 信号又标不上——词面规则
    # 补标（burlnest 实测：162 个扩展词 0 标签，意图维度整轮失效）
    cand = classify_candidate({"text": "cat urn etsy", "is_expansion": True},
                              profile="consumer")
    assert cand["intent_tags"] == ["BOFU"]

    cand = classify_candidate({"text": "memory box ideas", "is_expansion": True},
                              profile="consumer")
    assert cand["intent_tags"] == ["MOFU"]


def test_site_copy_word_not_surface_tagged():
    # 词面规则只作用于搜索语言词（manual_seed / 扩展词），站内操作文案不套用
    cand = classify_candidate({"text": "cat urn etsy"}, profile="consumer")
    assert cand["intent_tags"] == []


def test_manual_seed_gets_surface_intent_tags():
    cand = classify_candidate(
        {"text": "wooden gift box price", "source_dimension": "manual_seed"},
        profile="consumer")
    assert "BOFU" in cand["intent_tags"]


def test_surface_rule_does_not_duplicate_profile_tag():
    # profile 已标 BOFU（best）时，词面规则不重复追加
    cand = classify_candidate({"text": "best cat urn", "is_expansion": True},
                              profile="consumer")
    assert cand["intent_tags"] == ["BOFU"]


def test_cluster_label_uses_dimension_when_value_equals_category():
    # site-pages 种子：source_value 与 category 同为页面 slug，label 不能渲染成
    # 「white-background · white-background」，改用文案类型（faq）
    candidates = [
        {"text": "q1", "category": "white-background",
         "source_dimension": "faq", "source_value": "white-background"},
        {"text": "q2", "category": "white-background",
         "source_dimension": "faq", "source_value": "white-background"},
        {"text": "t1", "category": "white-background",
         "source_dimension": "page_title", "source_value": "white-background"},
    ]
    clusters = cluster_candidates(candidates)
    labels = {c["cluster_label"] for c in clusters}
    assert labels == {"white-background · faq", "white-background · page_title"}


def test_cluster_label_product_specs_branch_unchanged():
    # product-specs 分支：value != category，label 仍是「品类 · 规格值」
    candidates = [
        {"text": "a", "category": "wooden watch box",
         "source_dimension": "moq", "source_value": "300pcs"},
    ]
    clusters = cluster_candidates(candidates)
    assert clusters[0]["cluster_label"] == "wooden watch box · 300pcs"


def test_affiliate_mode_wholesale_not_bofu():
    # sale 是 wholesale 的子串——affiliate 模式词面规则不含 sale，
    # B2B 词不能被误标 BOFU（burlnest 实测踩过）
    cand = classify_candidate(
        {"text": "wooden gift box wholesale", "is_expansion": True},
        profile="consumer", site_mode="affiliate")
    assert "BOFU" not in cand["intent_tags"]


def test_affiliate_mode_price_band_and_audience_words():
    cand = classify_candidate(
        {"text": "wooden gift box under 100", "is_expansion": True},
        profile="consumer", site_mode="affiliate")
    assert "BOFU" in cand["intent_tags"]

    cand = classify_candidate(
        {"text": "keepsake box for wedding", "is_expansion": True},
        profile="consumer", site_mode="affiliate")
    assert "MOFU" in cand["intent_tags"]  # " for " 场景词


def test_b2b_mode_bulk_is_bofu():
    cand = classify_candidate(
        {"text": "wooden watch box bulk", "is_expansion": True},
        profile="b2b", site_mode="b2b")
    assert "BOFU" in cand["intent_tags"]


def test_site_mode_defaults_follow_profile():
    # 不显式传 site_mode：consumer→affiliate、b2b→b2b
    cand = classify_candidate(
        {"text": "wooden gift box under 100", "is_expansion": True},
        profile="consumer")
    assert "BOFU" in cand["intent_tags"]
