"""seed 可选扩词变体：alphabet_soup / 意图模板 / 随机休眠。默认路径零变化。"""
import pytest
from keyword_research.pipeline import seed


def _cand(text, occ=10):
    return {
        "text": text, "category": "widget", "source_dimension": "material",
        "source_value": "wood", "occurrence_count": occ, "modifier": "wholesale",
        "is_expansion": False,
    }


def test_default_path_makes_one_query_per_candidate(monkeypatch):
    # 不开变体：每个候选恰好一次 suggest 调用（与旧行为一致）。
    calls = []
    monkeypatch.setattr(seed, "time", __import__("types").SimpleNamespace(
        sleep=lambda s: pytest.fail("默认路径不应休眠")))

    def fn(q):
        calls.append(q)
        return {"suggestions": []}

    seed.expand_with_suggestions([_cand("a"), _cand("b")], suggest_fn=fn)
    assert calls == ["a", "b"]


def test_alphabet_soup_appends_letter_queries(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(q):
        calls.append(q)
        return {"suggestions": []}

    seed.expand_with_suggestions([_cand("seed")], suggest_fn=fn, alphabet_soup=True)
    assert calls[0] == "seed"  # 基础查询最先
    assert len(calls) == 1 + 26
    assert calls[1] == "seed a"
    assert calls[-1] == "seed z"


def test_intent_templates_appended(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(q):
        calls.append(q)
        return {"suggestions": []}

    seed.expand_with_suggestions(
        [_cand("seed")], suggest_fn=fn,
        intent_templates=["free", "how to"],
    )
    assert calls == ["seed", "seed free", "seed how to"]


def test_variants_limited_to_top_n(monkeypatch):
    # 变体只作用于前 variant_top_n 个候选，后面的只查基础词。
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(q):
        calls.append(q)
        return {"suggestions": []}

    cands = [_cand(f"c{i}", occ=100 - i) for i in range(5)]
    seed.expand_with_suggestions(
        cands, suggest_fn=fn, alphabet_soup=True, variant_top_n=2,
    )
    # c0: 1+26, c1: 1+26, c2/c3/c4: 各 1 → 57
    assert len(calls) == 57
    assert calls.count("c2") == 1
    assert not any(q.startswith("c2 ") for q in calls)


def test_variant_suggestions_merge_and_inherit_metadata(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)

    def fn(q):
        if q == "seed free":
            return {"suggestions": ["seed free download"]}
        return {"suggestions": []}

    out = seed.expand_with_suggestions(
        [_cand("seed", occ=42)], suggest_fn=fn, intent_templates=["free"],
    )
    texts = [c["text"] for c in out]
    assert "seed free download" in texts
    new = next(c for c in out if c["text"] == "seed free download")
    assert new["is_expansion"] is True
    assert new["occurrence_count"] == 42
    assert new["source_dimension"] == "material"


def test_variant_queries_deduped_across_sources(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)

    def fn(q):
        # 所有查询都返回同一个词，最终只能有一条（结果需与种子词面重叠，
        # 否则被 clean_suggestion 的重叠闸拦下——那是另一个测试的主题）
        return {"suggestions": ["seed same result"]}

    out = seed.expand_with_suggestions(
        [_cand("seed")], suggest_fn=fn, alphabet_soup=True,
        intent_templates=["free"],
    )
    assert [c["text"] for c in out].count("seed same result") == 1


def test_failing_variant_query_does_not_block_others(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)

    def fn(q):
        if q == "seed a":
            raise RuntimeError("boom")
        return {"suggestions": [f"{q} ok"]}

    out = seed.expand_with_suggestions(
        [_cand("seed")], suggest_fn=fn, alphabet_soup=True,
    )
    texts = {c["text"] for c in out}
    assert "seed" in texts
    assert "seed b ok" in texts  # 后续查询不受影响
    assert "seed a ok" not in texts


def test_sleep_between_variant_queries_only(monkeypatch):
    # sleep_range 开启时：每次 suggest 后睡（最后一次除外）。
    sleeps = []
    monkeypatch.setattr(seed.time, "sleep", sleeps.append)
    monkeypatch.setattr(seed.random, "uniform", lambda a, b: 0.5)

    def fn(q):
        return {"suggestions": []}

    seed.expand_with_suggestions(
        [_cand("s")], suggest_fn=fn, intent_templates=["free", "vs"],
        sleep_range=(0.3, 1.0),
    )
    # 3 次查询 → 2 次休眠（最后一次不睡）
    assert sleeps == [0.5, 0.5]
