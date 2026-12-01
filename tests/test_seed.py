import json

import pytest
from keyword_research.pipeline import seed


def test_load_category_records_falls_back_to_non_detail_suffix_filename(tmp_path, monkeypatch):
    # 真实仓库里 git 只跟踪 {category}.json（无 -detail 后缀）；-detail.json 只是
    # 未提交的本机文件，不能作为唯一路径假设，否则 fresh clone/CI 上永远读不到数据。
    monkeypatch.setattr(seed, "SCRAPER_OUTPUT_ROOT", tmp_path)
    detail_dir = tmp_path / "zhihewood" / "detail"
    detail_dir.mkdir(parents=True)
    (detail_dir / "wooden-watch-box.json").write_text(
        json.dumps([{"categoryLabel": "Wooden watch box", "specifications": []}]),
        encoding="utf-8",
    )

    records = seed.load_category_records("zhihewood", "wooden-watch-box")
    assert len(records) == 1
    assert records[0]["categoryLabel"] == "Wooden watch box"


def test_missing_category_raises_with_traceable_path():
    with pytest.raises(seed.SeedDataMissingError, match="wooden-watch-box-nonexistent"):
        seed.load_category_records("zhihewood", "wooden-watch-box-nonexistent")


def test_load_real_wooden_watch_box_data():
    records = seed.load_category_records("zhihewood", "wooden-watch-box")
    assert len(records) == 112
    assert seed.category_label(records) == "Wooden watch box"


def test_aggregate_dimensions_normalizes_key_aliases():
    records = seed.load_category_records("zhihewood", "wooden-watch-box")
    counters = seed.aggregate_dimensions(records)
    assert set(counters.keys()) == {
        "material", "wood_type", "craft", "service", "delivery", "moq",
    }
    # 材质维度必须把"材质"/"表盒材质"/"外部材质"/"内层材料" 等别名都聚合进来，
    # 而不是只匹配"材质"这一个 key（否则会漏掉大部分记录）。
    assert counters["material"].most_common(3) == [
        ("木材", 90), ("MDF", 21), ("棉, 涤纶", 8),
    ]
    assert counters["moq"].most_common(3) == [
        ("300pcs", 28), ("300个", 9), ("300 Pcs", 6),
    ]


def test_generate_seed_candidates_deduplicates_and_caps():
    records = seed.load_category_records("zhihewood", "wooden-watch-box")
    counters = seed.aggregate_dimensions(records)
    candidates = seed.generate_seed_candidates(seed.category_label(records), counters)

    assert len(candidates) == 90  # 108 组合去重后（material/wood_type 的 Top-1 都是"木材"）
    assert len(candidates) <= 200

    # 每个候选词必须可追溯到具体真实规格值（spec Requirement 1 场景一）
    for cand in candidates:
        assert cand["source_dimension"] in counters
        assert cand["source_value"]
        assert cand["occurrence_count"] > 0

    # 真实 MOQ 差异化种子词必须存在（对应 tasks.md 6.2 的验收目标）
    moq_candidates = [c for c in candidates if c["source_dimension"] == "moq"]
    assert any(c["source_value"] == "300pcs" for c in moq_candidates)
    assert any("300pcs" in c["text"] and "wholesale" in c["text"] for c in candidates)

    # 去重时保留 occurrence_count 更高的来源：material 的"木材"(90) 应该赢过
    # wood_type 的"木材"(19)
    wood_material_candidate = next(
        c for c in candidates if c["source_value"] == "木材" and "wholesale" in c["text"]
    )
    assert wood_material_candidate["source_dimension"] == "material"
    assert wood_material_candidate["occurrence_count"] == 90


def test_generate_seed_candidates_respects_max_cap():
    counters = {
        "material": __import__("collections").Counter({"a": 5, "b": 4, "c": 3}),
    }
    candidates = seed.generate_seed_candidates(
        "widget", counters, modifiers=["x", "y", "z"], max_candidates=2
    )
    assert len(candidates) == 2
    # 截断时优先保留高频组合
    assert all(c["occurrence_count"] == 5 for c in candidates)


def test_expand_with_suggestions_inherits_parent_dimension_and_never_blocks():
    # 查询源锁死后夹具用 manual_seed 身份（seeds.yaml 手动种子）
    base = [{
        "text": "wooden watch box wholesale", "category": "wooden watch box",
        "source_dimension": "manual_seed", "source_value": "wooden watch box wholesale",
        "occurrence_count": 90, "modifier": None, "is_expansion": False,
    }]

    def ok_suggest(query):
        return {"suggestions": ["wooden watch box wholesale price"]}

    expanded = seed.expand_with_suggestions(base, suggest_fn=ok_suggest)
    assert len(expanded) == 2
    new_cand = expanded[1]
    assert new_cand["text"] == "wooden watch box wholesale price"
    assert new_cand["source_dimension"] == "manual_seed"
    assert new_cand["source_value"] == "wooden watch box wholesale"
    assert new_cand["is_expansion"] is True

    def failing_suggest(query):
        raise RuntimeError("network down")

    # 自动补全失败不得阻断流程，原始候选词必须原样保留
    result = seed.expand_with_suggestions(base, suggest_fn=failing_suggest)
    assert result == base


def test_expand_with_suggestions_reapplies_cap_after_expansion():
    # design doc Global Constraint：候选词笛卡尔积总量单次运行不超过 200 条。
    # 扩展阶段没有自己的上限就是不设上限，autocomplete 返回得越多，真实 API
    # 调用量就越不可控。
    base = [
        {"text": "seed-high", "category": "widget", "source_dimension": "manual_seed",
         "source_value": "seed-high", "occurrence_count": 100, "modifier": None,
         "is_expansion": False},
        {"text": "seed-mid", "category": "widget", "source_dimension": "manual_seed",
         "source_value": "seed-mid", "occurrence_count": 50, "modifier": None,
         "is_expansion": False},
        {"text": "seed-low", "category": "widget", "source_dimension": "manual_seed",
         "source_value": "seed-low", "occurrence_count": 1, "modifier": None,
         "is_expansion": False},
    ]

    def many_suggestions(query):
        return {"suggestions": [f"{query} suggestion {i}" for i in range(300)]}

    result = seed.expand_with_suggestions(base, suggest_fn=many_suggestions, max_candidates=10)

    assert len(result) == 10
    # 截断后应优先保留高频来源（occurrence_count 更高的候选词/其扩展词）——
    # seed-high(100) 一家产出的候选词数量已经远超 10，top 10 应全部来自它。
    assert all(c["occurrence_count"] == 100 for c in result)
