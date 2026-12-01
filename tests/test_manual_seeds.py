"""seeds.yaml 人工扩词种子：最小解析器、并入候选池、查询源锁死。

查询源锁死（2026-12 决策）：扩词查询只发给 seeds.yaml 手动种子，站内文案
/候选池一律不查；未配置的品类零查询（宁缺毋滥，不回退候选池）。
"""
from keyword_research.pipeline import seed


def _write_seeds(tmp_path, content):
    path = tmp_path / "seeds.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def _pool(text, dim="page_title"):
    return {
        "text": text, "category": "bg-remover", "source_dimension": dim,
        "source_value": "home", "occurrence_count": 5, "modifier": None,
        "is_expansion": False,
    }


# ── load_manual_seeds ───────────────────────────────────────────────


def test_load_missing_file_returns_empty(tmp_path):
    assert seed.load_manual_seeds("bg-remover", path=tmp_path / "nope.yaml") == []


def test_load_parses_only_requested_category(tmp_path):
    path = _write_seeds(tmp_path, """# 注释行
bg-remover:
  - remove background
  - "white background"
  # 品类内注释
  - 'passport photo'
other-site:
  - widget seed
""")
    assert seed.load_manual_seeds("bg-remover", path=path) == [
        "remove background", "white background", "passport photo",
    ]
    assert seed.load_manual_seeds("other-site", path=path) == ["widget seed"]
    assert seed.load_manual_seeds("missing-category", path=path) == []


def test_load_ignores_malformed_structure(tmp_path):
    # 超出「顶层键 + 缩进列表」子集的行静默跳过：解析失败表现为种子变少
    # 而不是崩溃（与 site_seeds 的解析策略一致）。
    path = _write_seeds(tmp_path, "just a prose line\n- orphan item\n")
    assert seed.load_manual_seeds("x", path=path) == []


# ── add_manual_seeds ────────────────────────────────────────────────


def test_add_manual_seeds_appends_with_manual_identity(tmp_path):
    path = _write_seeds(tmp_path, "bg-remover:\n  - remove background\n")
    pool = [_pool("some page title")]

    out = seed.add_manual_seeds(pool, "bg-remover", path=path)

    assert len(out) == 2
    manual = out[1]
    assert manual["text"] == "remove background"
    assert manual["source_dimension"] == "manual_seed"
    assert manual["occurrence_count"] == seed.MANUAL_SEED_WEIGHT
    assert manual["source_file"] == "seeds.yaml"
    assert manual["category"] == "bg-remover"
    assert manual["is_expansion"] is False


def test_add_manual_seeds_overrides_same_text_pool_candidate(tmp_path):
    # 同文本以 manual_seed 身份为准（它必须成为查询源），且不产生重复条目
    path = _write_seeds(tmp_path, "bg-remover:\n  - Remove Background\n")
    pool = [_pool("remove background", dim="page_title")]

    out = seed.add_manual_seeds(pool, "bg-remover", path=path)

    assert len(out) == 1
    assert out[0]["source_dimension"] == "manual_seed"


def test_add_manual_seeds_no_category_leaves_pool_unchanged(tmp_path):
    # 未配置的品类：候选池原样，不加任何手动种子（扩词也就零查询）
    path = _write_seeds(tmp_path, "bg-remover:\n  - remove background\n")
    pool = [_pool("wooden watch box moq")]

    out = seed.add_manual_seeds(pool, "wooden-watch-box", path=path)

    assert len(out) == 1
    assert all(c["source_dimension"] != "manual_seed" for c in out)


# ── expand：查询源锁死 ─────────────────────────────────────────────


def test_expand_zero_queries_without_manual_seeds(monkeypatch):
    # 池里全是站内文案（无 manual_seed）：候选原样保留，suggest 一次都不发
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(query):
        calls.append(query)
        return {"suggestions": ["should never appear"]}

    pool = [
        _pool("faq question about pricing", dim="faq"),
        _pool("drop the photo to upload", dim="step_title"),
        _pool("page description sentence here", dim="page_description"),
    ]
    out = seed.expand_with_suggestions(pool, suggest_fn=fn)

    assert calls == []
    assert [c["text"] for c in out] == [c["text"] for c in pool]


def test_expand_queries_only_manual_seed_candidates(monkeypatch):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(query):
        calls.append(query)
        return {"suggestions": []}

    pool = [
        _pool("faq question about pricing", dim="faq"),
        _pool("Download the JPEG", dim="step_title"),
        {"text": "remove background", "category": "bg-remover",
         "source_dimension": "manual_seed", "source_value": "remove background",
         "occurrence_count": seed.MANUAL_SEED_WEIGHT, "modifier": None,
         "is_expansion": False},
    ]
    seed.expand_with_suggestions(pool, suggest_fn=fn)

    assert calls == ["remove background"]


def test_expand_children_are_not_requeried(monkeypatch):
    # 扩词产物（is_expansion=True）即使继承 manual_seed 身份也不回灌重查
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(query):
        calls.append(query)
        return {"suggestions": ["remove background online free"]
                if query == "remove background" else []}

    pool = [{
        "text": "remove background", "category": "bg-remover",
        "source_dimension": "manual_seed", "source_value": "remove background",
        "occurrence_count": seed.MANUAL_SEED_WEIGHT, "modifier": None,
        "is_expansion": False,
    }]
    out = seed.expand_with_suggestions(pool, suggest_fn=fn)

    assert calls == ["remove background"]  # 子词不再发查询
    assert any(c["is_expansion"] for c in out)
