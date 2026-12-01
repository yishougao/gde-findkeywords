"""扩词质量闸与查询源锁死：只有 seeds.yaml 手动种子发查询 + 扩词结果四道
清洗（bg-remover 实测回归）。

用例里的跑偏样例全部来自 output/bg-remover/candidates.json 的真实污染数据，
不是凭空编的——闸门阈值（7 词、重叠 >0.5）就是对着这些样例定的。
"""
from keyword_research.pipeline import seed


def _cand(text, occ=10, dim="manual_seed"):
    # 默认 manual_seed（查询源身份）；测试池来源时显式传 dim。
    return {
        "text": text, "category": "bg", "source_dimension": dim,
        "source_value": text if dim == "manual_seed" else "bg",
        "occurrence_count": occ, "modifier": None,
        "is_expansion": False,
    }


def _expand(monkeypatch, cands, suggestions_map):
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)
    calls = []

    def fn(q):
        calls.append(q)
        return {"suggestions": suggestions_map.get(q, [])}

    out = seed.expand_with_suggestions(cands, suggest_fn=fn)
    return out, calls


def test_long_seed_skipped_for_query_but_kept_as_candidate(monkeypatch):
    # 整句种子（实测尾部漂移的根源）不发查询，但仍是可追溯的候选词
    long_text = ("Lossless alpha channel isolation for designers, "
                 "editors, and studios")
    assert len(long_text.split()) > seed.MAX_SEED_QUERY_WORDS

    out, calls = _expand(monkeypatch, [_cand(long_text), _cand("short seed")], {})

    assert calls == ["short seed"]
    assert long_text in [c["text"] for c in out]


def test_non_ascii_suggestion_dropped(monkeypatch):
    # 实测污染：日文补全混进英文站（candidates.json 里 33 条非 ASCII）
    out, _ = _expand(
        monkeypatch, [_cand("passport photo")],
        {"passport photo": ["passport photo とは", "passport photo から探す"]},
    )
    assert [c["text"] for c in out] == ["passport photo"]


def test_long_suggestion_dropped(monkeypatch):
    # 实测污染：种子+跑偏后缀拼接（"…your device ran into"，11 词）
    drifted = ("Headshot crops and background replacement directly on "
               "your device ran into")
    assert len(drifted.split()) > seed.MAX_SUGGESTION_WORDS

    out, _ = _expand(
        monkeypatch, [_cand("background replacement")],
        {"background replacement": [drifted]},
    )
    assert len(out) == 1  # 只剩种子本身


def test_negative_suggestion_dropped(monkeypatch):
    # 实测污染：本地线下词与语义串味词（重叠闸拦不住 noodles，负向词表兜底）
    out, _ = _expand(
        monkeypatch, [_cand("instant white background")],
        {"instant white background": [
            "instant noodles white background",
            "id passport photos near me",
            "vue export default",
        ]},
    )
    assert [c["text"] for c in out] == ["instant white background"]


def test_unrelated_suggestion_dropped_by_overlap(monkeypatch):
    # 实测污染："Precision cutouts" 扩出的跑偏词。前两个只靠重叠闸拦
    # （重叠恰好 0.5，取严格大于才拦得住），后三个命中负向词表。
    out, _ = _expand(
        monkeypatch, [_cand("Precision cutouts")],
        {"Precision cutouts": [
            "precision cutter & tool",           # 1/2 = 0.5，仅重叠闸
            "precision cut kits rc",             # 1/2 = 0.5，仅重叠闸
            "precision cuts in cooking",         # 负向词表
            "precision cut hair salon",          # 负向词表
            "precision cut contracting llc",     # 负向词表
        ]},
    )
    assert [c["text"] for c in out] == ["Precision cutouts"]


def test_related_suggestions_kept(monkeypatch):
    # 闸门不能误杀：正常联想（种子词面覆盖过半）必须保留
    out, _ = _expand(
        monkeypatch, [_cand("Client-side image compression")],
        {"Client-side image compression": [
            "client side image compression javascript",  # 种子 3/3
            "client side image compression",             # 子集，2/2... 见下
        ]},
    )
    texts = [c["text"] for c in out]
    assert "client side image compression javascript" in texts
    assert "client side image compression" in texts


def test_seed_plus_template_suggestion_kept(monkeypatch):
    # 变体查询的结果只与父种子比重叠："seed word free download" 覆盖种子
    # 全部内容词，不能因为结果里多了修饰词就被拦
    monkeypatch.setattr(seed.time, "sleep", lambda s: None)

    def fn(q):
        return {"suggestions": ["seed word free download"]
                if q == "seed word free" else []}

    out = seed.expand_with_suggestions(
        [_cand("seed word")], suggest_fn=fn, intent_templates=["free"],
    )
    assert "seed word free download" in [c["text"] for c in out]


def test_single_content_word_seed_not_expanded(monkeypatch):
    # 实测污染：步骤标题 "Download" 扩出 download firefox/anydesk/windows 11
    # 并冲上机会分榜首——单 token 种子与任何同词结果重叠率恒为 1.0，
    # 词面闸拦不住，只能在查询端挡住。
    out, calls = _expand(
        monkeypatch, [_cand("Download", occ=50), _cand("white background")],
        {"white background": ["white background remover app"]},
    )

    assert calls == ["white background"]  # 单内容词种子不发查询
    texts = [c["text"] for c in out]
    assert "Download" in texts  # 仍保留为可追溯候选词
    assert "white background remover app" in texts


def test_clean_suggestion_direct():
    tokens = seed.tokenize("precision cutouts")
    assert seed.clean_suggestion("precision cutouts free", tokens) is not None
    assert seed.clean_suggestion("precision cuts in cooking", tokens) is None
    assert seed.clean_suggestion("what is日本語", tokens) is None
    assert seed.clean_suggestion("a b c d e f g h", tokens) is None  # 8 词
    # 种子没有内容词时跳过重叠闸（无法判定），其余闸仍生效
    assert seed.clean_suggestion("anything clean", set()) is not None


def test_pool_candidates_never_queried_only_manual_seeds_expand(monkeypatch):
    # 查询源锁死（2026-12 决策）：站内文案（步骤标题/页面标题/FAQ/llms 描述）
    # 一律不发 Autocomplete 查询——bg-remover 实测「Download the JPEG」扩出 13 条
    # 下载站弱词（6 条混进 gap 选题）、19 条 step_title 扩词全是弱词。
    # 只有 seeds.yaml 手动种子（manual_seed）发查询；池内其他来源零查询。
    pool = [
        _cand("Download the JPEG", dim="step_title"),
        _cand("Remove Background Online", dim="page_title"),
        _cand("Is this really free?", dim="faq"),
        _cand("Use the compressor tool", dim="llms_page"),
        _cand("white background"),  # manual_seed
    ]

    out, calls = _expand(
        monkeypatch, pool,
        {"white background": ["white background remover app"]},
    )

    assert calls == ["white background"]  # 只有手动种子发查询
    texts = [x["text"] for x in out]
    # 池来源种子全部原样保留为可追溯候选词
    assert "Download the JPEG" in texts
    assert "Is this really free?" in texts
    assert "white background remover app" in texts
