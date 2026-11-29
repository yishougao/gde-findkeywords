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
