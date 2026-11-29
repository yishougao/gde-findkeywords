"""pipeline/cluster.py — Phase Cluster: 规则式分组，分组键 = (品类名, 主属性
维度, 属性值)。不引入 embedding/ML（design doc §聚类，放弃方案见该节）。

product-specs 种子：键 = (品类, 规格维度, 规格值)，label「品类 · 规格值」。
site-pages 种子：source_value 与 category 同为页面 slug，键实际是 (页, 文案
类型)，此时 label 改用文案类型（faq/page_title...），避免「slug · slug」重复。"""
from __future__ import annotations


def cluster_candidates(candidates: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for cand in candidates:
        key = (cand["category"], cand["source_dimension"], cand["source_value"])
        if key not in groups:
            if cand["source_value"] == cand["category"]:
                tail = cand["source_dimension"]
            else:
                tail = cand["source_value"]
            groups[key] = {
                "cluster_key": "::".join(key),
                "cluster_label": f"{cand['category']} · {tail}",
                "candidates": [],
            }
        cand["cluster_key"] = groups[key]["cluster_key"]
        groups[key]["candidates"].append(cand)
    return sorted(groups.values(), key=lambda g: -len(g["candidates"]))
