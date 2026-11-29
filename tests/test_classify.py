# scripts/keyword-research/tests/test_classify.py
from keyword_research.pipeline.classify import classify_candidate


def test_transactional_signal_tags_bofu():
    cand = classify_candidate({"text": "wooden watch box wholesale supplier"})
    assert "BOFU" in cand["intent_tags"]


def test_informational_signal_tags_mofu():
    cand = classify_candidate({"text": "how to clean a wooden watch box"})
    assert "MOFU" in cand["intent_tags"]


def test_question_form_is_geo_friendly():
    cand = classify_candidate({"text": "what is the best wooden watch box material"})
    assert cand["geo_friendly"] is True


def test_non_question_non_faq_is_not_geo_friendly():
    cand = classify_candidate({"text": "wooden watch box wholesale"})
    assert cand["geo_friendly"] is False


def test_tags_are_not_mutually_exclusive():
    # spec: 一个候选词可以同时是 BOFU + GEO 友好
    cand = classify_candidate({"text": "how to find a wooden watch box manufacturer"})
    assert "BOFU" in cand["intent_tags"]
    assert "MOFU" in cand["intent_tags"]
    assert cand["geo_friendly"] is True
