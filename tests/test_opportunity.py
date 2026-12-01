"""机会分：意图价值阶梯、Measured 才出数、NOT_SCORED 不伪造。"""
from keyword_research.pipeline import opportunity


def _cand(tags, difficulty, domains=None):
    cand = {"text": "x", "intent_tags": tags, "difficulty_label": difficulty}
    if domains is not None:
        cand["signals"] = {"firecrawl": {"competitor_domain_count": domains}}
    return cand


def test_intent_value_ladder():
    # 本包标签语义：BOFU 3 / MOFU 2 / 无标签 1，两者都有取最高
    assert opportunity.intent_value(["BOFU"]) == 3
    assert opportunity.intent_value(["MOFU"]) == 2
    assert opportunity.intent_value(["BOFU", "MOFU"]) == 3
    assert opportunity.intent_value([]) == 1


def test_scored_when_measured():
    cand = _cand(["BOFU"], "Measured", domains=1)
    opportunity.score_opportunity(cand)

    # 3 / (1 + 1) = 1.5
    assert cand["opportunity"] == 1.5
    assert cand["opportunity_evidence"] == "Calculated"
    assert "opportunity_reason" not in cand


def test_not_scored_when_difficulty_estimated():
    # 关键输入（竞争数据）是 Estimated → 一律 NOT_SCORED，绝不给数字
    cand = _cand(["BOFU"], "Estimated")
    opportunity.score_opportunity(cand)

    assert cand["opportunity"] == "NOT_SCORED"
    assert cand["opportunity_evidence"] == "Estimated"
    assert "no SERP data" in cand["opportunity_reason"]


def test_more_competitors_means_lower_score():
    low = _cand(["MOFU"], "Measured", domains=1)
    high = _cand(["MOFU"], "Measured", domains=5)
    opportunity.score_all([low, high])

    assert low["opportunity"] > high["opportunity"]


def test_score_all_counts_and_never_mixes_scored_with_not_scored():
    a = _cand(["BOFU"], "Measured", domains=1)
    b = _cand([], "Estimated")
    stats = opportunity.score_all([a, b])

    assert stats["opportunity_scored"] == 1
    assert stats["opportunity_not_scored"] == 1
    assert "NOT_SCORED" in stats["note"]
    assert a["opportunity"] != "NOT_SCORED"
    assert b["opportunity"] == "NOT_SCORED"


def test_untagged_measured_gets_conservative_score():
    # 无标签 → intent_value 1（保守默认，不虚高）
    cand = _cand([], "Measured", domains=1)
    opportunity.score_opportunity(cand)
    assert cand["intent_value"] == 1
    assert cand["opportunity"] == 0.5


# ── 加权分母：弱竞品蓝海提分 / 工具巨头降分（2026-12 优化）──────────


def _cand_domains(domain_list, tags=("BOFU",)):
    return {
        "text": "x", "intent_tags": list(tags), "difficulty_label": "Measured",
        "signals": {"serper": {
            "competitor_domain_count": len(domain_list),
            "competitor_domains": domain_list,
        }},
    }


def test_weighted_denominator_orders_weak_over_neutral_over_giant():
    weak = _cand_domains(["reddit.com", "quora.com", "facebook.com",
                          "pinterest.com", "forums.example.com"])
    neutral = _cand_domains(["a.com", "b.com", "c.com", "d.com", "e.com"])
    giant = _cand_domains(["canva.com", "adobe.com", "remove.bg",
                           "photoroom.com", "www.canva.com"])
    opportunity.score_all([weak, neutral, giant])

    # 前 5 全是 UGC → 提分；全巨头 → 降分；中性居中（蓝海词排最前）
    assert weak["opportunity"] > neutral["opportunity"] > giant["opportunity"]
    # 3/(1+2.5)=0.86 > 3/(1+5)=0.5 > 3/(1+10)=0.27
    assert (weak["opportunity"], neutral["opportunity"], giant["opportunity"]) == \
        (0.86, 0.5, 0.27)
    assert weak["opportunity_detail"] == {
        "effective_competitors": 2.5, "weak": 5, "giant": 0}
    assert giant["opportunity_detail"]["giant"] == 5


def test_competitor_weight_matching_rules():
    # www 前缀剥离、子域后缀匹配、forums. 前缀匹配、中性回退
    assert opportunity.competitor_weight("www.reddit.com") == 0.5
    assert opportunity.competitor_weight("old.reddit.com") == 0.5
    assert opportunity.competitor_weight("blog.adobe.com") == 2.0
    assert opportunity.competitor_weight("forums.photography.com") == 0.5
    assert opportunity.competitor_weight("nytimes.com") == 1.0


def test_count_only_signal_falls_back_to_neutral_weights():
    # 信号只有 count 没有域名列表（旧数据/简化构造）：按中性权重折算，
    # 退化为旧公式 3/(1+3)，不虚构区分度
    cand = _cand(["BOFU"], "Measured", domains=3)
    opportunity.score_opportunity(cand)
    assert cand["opportunity"] == 0.75
    assert "opportunity_detail" not in cand


def _serper_cand(text, domains):
    return {
        "text": text, "intent_tags": [], "difficulty_label": "Measured",
        "signals": {"serper": {
            "competitor_domains": domains,
            "competitor_domain_count": len(domains),
        }},
    }


def test_brand_navigational_discount():
    # 前排只有品牌官网 → 导航词，机会分 ×0.2（westpack 实测 0.5 → 0.1）
    cand = _serper_cand("wooden gift boxes westpack", ["www.westpack.com"])
    opportunity.score_opportunity(cand)

    assert cand["brand_navigational"] is True
    assert cand["opportunity"] == 0.1  # 1/(1+1) × 0.2


def test_brand_check_survives_multi_domain_same_brand():
    # gateway 前 3 个域名全是 gateway 家族：域名数 >2 也照样识别
    cand = _serper_cand("gateway pet memorial urns", [
        "www.gatewaypetmemorial.com", "gatewaypetcemetery.com",
        "gatewaypetaftercare.com",
    ])
    opportunity.score_opportunity(cand)
    assert cand["brand_navigational"] is True


def test_platform_domains_exempt_from_brand_check():
    # cat urn etsy：前排是渠道平台，不是品牌站——不打折
    cand = _serper_cand("cat urn etsy", ["www.etsy.com"])
    opportunity.score_opportunity(cand)

    assert cand["brand_navigational"] is False
    assert cand["opportunity"] == 0.5  # 1/(1+1)，无折扣


def test_mixed_competitors_not_flagged_as_brand():
    # 非平台域名不含候选词（≥5 字符）→ 正常竞争，不判品牌
    cand = _serper_cand("jewelry box wood",
                        ["brusso.com", "www.woodcraft.com", "www.amazon.com"])
    opportunity.score_opportunity(cand)
    assert cand["brand_navigational"] is False

