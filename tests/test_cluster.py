from keyword_research.pipeline.cluster import cluster_candidates


def test_groups_by_category_dimension_and_value():
    candidates = [
        {"text": "wooden watch box oak wholesale", "category": "wooden watch box",
         "source_dimension": "wood_type", "source_value": "橡木/胡桃木"},
        {"text": "wooden watch box oak supplier", "category": "wooden watch box",
         "source_dimension": "wood_type", "source_value": "橡木/胡桃木"},
        {"text": "wooden watch box 300pcs moq wholesale", "category": "wooden watch box",
         "source_dimension": "moq", "source_value": "300pcs"},
    ]
    clusters = cluster_candidates(candidates)

    assert len(clusters) == 2
    oak_cluster = next(c for c in clusters if "橡木/胡桃木" in c["cluster_label"])
    assert len(oak_cluster["candidates"]) == 2
    for cand in oak_cluster["candidates"]:
        assert cand["cluster_key"] == oak_cluster["cluster_key"]


def test_sorted_by_cluster_size_descending():
    candidates = [
        {"text": "a", "category": "c", "source_dimension": "material", "source_value": "v1"},
        {"text": "b", "category": "c", "source_dimension": "material", "source_value": "v2"},
        {"text": "c", "category": "c", "source_dimension": "material", "source_value": "v2"},
    ]
    clusters = cluster_candidates(candidates)
    assert len(clusters[0]["candidates"]) == 2
    assert len(clusters[1]["candidates"]) == 1
