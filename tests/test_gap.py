"""gap 阶段：covered/gap 判定、建议集合、报告渲染与 CLI 接线。"""
import json

from keyword_research.pipeline import gap
from tests.test_site_seeds import fixture_site  # noqa: F401  复用夹具站点


def _article(article_id="how-to-white-background",
             title="How to get a white background on a product photo",
             excerpt="", tags=None, keywords=None):
    return {
        "id": article_id, "title": title, "excerpt": excerpt,
        "category": "White Background", "collection": "guides",
        "tags": tags or [], "keywords": keywords or [],
        "path": f"src/content/guides/{article_id}.md",
    }


def _cand(text, **extra):
    return {"text": text, **extra}


def test_tokenize_drops_stopwords_and_fragments():
    tokens = gap.tokenize("How to get a white background on a product photo")
    assert "white" in tokens and "background" in tokens
    assert "how" not in tokens and "the" not in tokens and "a" not in tokens


def test_covered_when_candidate_matches_article_title():
    candidates = [_cand("how to get a white background on a product photo")]
    stats = gap.analyze(candidates, [_article()])

    assert stats["active"] is True
    assert stats["covered"] == 1
    assert candidates[0]["content_status"] == "covered"
    assert candidates[0]["covered_by"] == "how-to-white-background"
    assert "suggested_collection" not in candidates[0]


def test_gap_when_no_article_covers_candidate():
    candidates = [_cand("free online background remover no watermark")]
    stats = gap.analyze(candidates, [_article()])

    assert stats["gap"] == 1
    assert candidates[0]["content_status"] == "gap"
    assert "covered_by" not in candidates[0]


def test_single_token_overlap_is_not_coverage():
    # 只共享一个内容词（compression）不够——MIN_MATCHED_TOKENS 拦住弱匹配
    candidates = [_cand("image compression ratio explained")]
    article = _article(title="Compression", excerpt="")
    stats = gap.analyze(candidates, [article])
    assert candidates[0]["content_status"] == "gap"


def test_inactive_when_no_articles():
    candidates = [_cand("anything")]
    stats = gap.analyze(candidates, [])
    assert stats["active"] is False
    assert "content_status" not in candidates[0]  # 不标注，调用方据此跳过 gap.md


def test_single_content_token_candidate_not_annotated():
    # 单内容词候选（步骤标题「Download」）永远凑不满 MIN_MATCHED_TOKENS 个匹配词，
    # 结构性必然判 gap——不标注，选题清单就不会出现「Download — BOFU」垃圾条目。
    candidates = [_cand("Download"), _cand("free online background remover no watermark")]
    stats = gap.analyze(candidates, [_article()])

    assert "content_status" not in candidates[0]
    assert stats["gap"] == 1  # 多词候选照常标注
    assert candidates[1]["content_status"] == "gap"


def test_onpage_doc_does_not_cover_but_leaves_hint():
    # 判定语义（2026-12 决策）：工具页 FAQ 不算「已有博客承接」——高价值选题
    # 不再被工具页文案误杀进 covered；但提示保留（onpage_mentioned）。
    candidates = [_cand("Is this background remover really free?")]
    onpage = [{
        "id": "faq:home", "title": "Is this background remover really free?",
        "excerpt": "", "category": "", "tags": [], "keywords": [],
    }]
    stats = gap.analyze(candidates, [_article()], onpage=onpage)

    assert candidates[0]["content_status"] == "gap"
    assert candidates[0]["onpage_mentioned"] == "faq:home"
    assert "covered_by" not in candidates[0]
    assert stats["onpage"] == 1
    assert stats["gap"] == 1


def test_onpage_only_site_inactive():
    # 没有正式文章（src/content）可比：gap 判定不激活——工具页不参与判定，
    # 全量 gap 是同义反复（调用方据此跳过 gap.md）。
    candidates = [_cand("anything odd")]
    onpage = [{
        "id": "page_title:home", "title": "Instant white background",
        "excerpt": "", "category": "", "tags": [], "keywords": [],
    }]
    stats = gap.analyze(candidates, [], onpage=onpage)
    assert stats["active"] is False
    assert "content_status" not in candidates[0]


def test_suggest_collection_rules():
    assert gap.suggest_collection(_cand("jpg vs png vs webp")) == "reviews"
    assert gap.suggest_collection(_cand("best background remover alternatives")) == "reviews"
    assert gap.suggest_collection(_cand("how to make an id photo at home")) == "guides"
    assert gap.suggest_collection(_cand("why does my jpeg have a background")) == "research"
    assert gap.suggest_collection(_cand("transparent png for stickers")) == "research"


def test_analyze_uses_tags_and_keywords_for_matching():
    # 标题不同但 tags/keywords 命中也算 covered（frontmatter 是站点自己的 SEO 声明）
    candidates = [_cand("white background product photo")]
    article = _article(title="Marketplace listing basics",
                       keywords=["white background", "product photo"])
    gap.analyze(candidates, [article])
    assert candidates[0]["content_status"] == "covered"


def test_render_gap_md_groups_gaps_by_collection():
    candidates = [
        _cand("how to remove background from id photo", content_status="gap",
              suggested_collection="guides", intent_tags=["MOFU"], geo_friendly=True,
              difficulty_label="Estimated"),
        _cand("jpg vs png", content_status="gap", suggested_collection="reviews",
              intent_tags=[], geo_friendly=False, difficulty_label="Measured"),
        _cand("how to get a white background", content_status="covered",
              covered_by="how-to-white-background"),
    ]
    stats = {"articles": 5, "covered": 1, "gap": 2, "active": True}

    md = gap.render_gap_md("shedbg", candidates, stats)

    assert "gap → guides（1）" in md
    assert "gap → reviews（1）" in md
    assert "covered（1）" in md
    assert "how-to-white-background" in md


def test_render_gap_md_shows_onpage_hint():
    candidates = [
        _cand("is this background remover really free", content_status="gap",
              suggested_collection="research", onpage_mentioned="faq:home",
              intent_tags=[], geo_friendly=False, difficulty_label="Estimated"),
        _cand("plain gap word", content_status="gap",
              suggested_collection="research", intent_tags=[],
              geo_friendly=False, difficulty_label="Estimated"),
    ]
    stats = {"articles": 5, "onpage": 3, "covered": 0, "gap": 2,
             "active": True}

    md = gap.render_gap_md("shedbg", candidates, stats)

    assert "工具页已提及 `faq:home`" in md
    assert md.count("工具页已提及") == 1  # 没提示的词不显示
    assert "仅作提示，不计入 covered" in md


def test_report_writes_gap_md_only_when_active(tmp_path):
    from keyword_research.pipeline import report

    candidates = [_cand("x", content_status="gap", suggested_collection="research")]
    clusters = [{"cluster_key": "k", "cluster_label": "l", "candidates": candidates}]
    context = {"status": "not_found", "source": "Wikimedia Pageviews", "note": "n/a"}

    report.write_report("c", candidates, clusters, context,
                        output_root=tmp_path, gap_stats={"active": False})
    assert not (tmp_path / "c" / "gap.md").exists()

    report.write_report("c", candidates, clusters, context, output_root=tmp_path,
                        gap_stats={"articles": 1, "covered": 0, "gap": 1,
                                   "active": True})
    assert (tmp_path / "c" / "gap.md").exists()


def test_snapshot_includes_gap_md(tmp_path):
    from keyword_research.pipeline import report

    candidates = [_cand("x", content_status="gap", suggested_collection="research")]
    clusters = [{"cluster_key": "k", "cluster_label": "l", "candidates": candidates}]
    context = {"status": "not_found", "source": "Wikimedia Pageviews", "note": "n/a"}

    report.write_report("c", candidates, clusters, context,
                        output_root=tmp_path,
                        gap_stats={"articles": 1, "covered": 0, "gap": 1,
                                   "active": True})
    snap_dirs = list((tmp_path / "c" / "history").iterdir())
    assert len(snap_dirs) == 1
    assert (snap_dirs[0] / "gap.md").exists()


def test_stale_gap_md_removed_when_gap_inactive(tmp_path):
    # 上一轮 gap 激活写了 gap.md，新一轮 gap 未激活：旧文件必须删掉，
    # 否则顶层镜像里留着过期的选题报告误导读者。
    from keyword_research.pipeline import report

    candidates = [_cand("x", content_status="gap", suggested_collection="research")]
    clusters = [{"cluster_key": "k", "cluster_label": "l", "candidates": candidates}]
    context = {"status": "not_found", "source": "Wikimedia Pageviews", "note": "n/a"}

    report.write_report("c", candidates, clusters, context, output_root=tmp_path,
                        gap_stats={"articles": 1, "covered": 0, "gap": 1,
                                   "active": True})
    assert (tmp_path / "c" / "gap.md").exists()

    report.write_report("c", candidates, clusters, context, output_root=tmp_path,
                        gap_stats={"active": False})
    assert not (tmp_path / "c" / "gap.md").exists()
    # 三件套照常是最新镜像
    assert (tmp_path / "c" / "candidates.json").exists()


def test_cli_site_pages_run_produces_gap_md(fixture_site, tmp_path, monkeypatch):
    # 端到端：site-pages 运行自动激活 gap（fixture 站点带一篇 guides 文章）
    from keyword_research import cli
    from keyword_research.pipeline import score
    from keyword_research.connectors._errors import QuotaExceededError

    monkeypatch.setattr(cli, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(cli.suggest, "suggest", lambda q, **k: {"suggestions": []})

    def fake_firecrawl(query, limit=5):
        raise QuotaExceededError("simulated")

    monkeypatch.setattr(score, "firecrawl_search", fake_firecrawl)
    monkeypatch.setattr(score.pageviews, "series",
                        lambda a, **k: {"total": 0, "error": "no data"})
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")

    exit_code = cli.main([
        "--category", "shedbg", "--seed-source", "site-pages",
        "--site-root", str(fixture_site), "--output-dir", str(tmp_path), "--json",
    ])

    assert exit_code == 0
    assert (tmp_path / "shedbg" / "gap.md").exists()
    candidates = json.loads(
        (tmp_path / "shedbg" / "candidates.json").read_text(encoding="utf-8")
    )
    assert all("content_status" in c for c in candidates)


def test_cli_product_specs_run_has_no_gap_md(tmp_path, monkeypatch):
    # product-specs 不给 --site-root：行为与原版一致，不跑 gap、不写 gap.md
    from keyword_research import cli
    from keyword_research.pipeline import score
    from keyword_research.connectors._errors import QuotaExceededError

    monkeypatch.setattr(cli, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(cli.suggest, "suggest", lambda q, **k: {"suggestions": []})

    def fake_firecrawl(query, limit=5):
        raise QuotaExceededError("simulated")

    monkeypatch.setattr(score, "firecrawl_search", fake_firecrawl)
    monkeypatch.setattr(score.pageviews, "series",
                        lambda a, **k: {"total": 0, "error": "no data"})
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")

    exit_code = cli.main([
        "--category", "wooden-watch-box", "--output-dir", str(tmp_path), "--json",
    ])

    assert exit_code == 0
    assert not (tmp_path / "wooden-watch-box" / "gap.md").exists()


def test_suggest_collection_affiliate_routing():
    # 导购形态（2026-12 重写）：价格带/渠道/定制/人群场景 → reviews
    assert gap.suggest_collection(_cand("wooden gift box under 100")) == "reviews"
    assert gap.suggest_collection(_cand("cat urn etsy")) == "reviews"
    assert gap.suggest_collection(_cand("memory box for baby")) == "reviews"
    assert gap.suggest_collection(_cand("keepsake box custom")) == "reviews"
    # 指南形态 → guides；ideas 先于 for 场景判定（gift ideas for friend 是清单教程）
    assert gap.suggest_collection(_cand("memory box ideas")) == "guides"
    assert gap.suggest_collection(_cand("pet loss gift ideas for friend")) == "guides"
    # how to 先于 for：教程形态不被场景词劫持
    assert gap.suggest_collection(
        _cand("how to choose a pet urn for ashes")) == "guides"
    # 光杆名词与行业词 → research
    assert gap.suggest_collection(_cand("pet ashes jewellery uk")) == "research"


def test_suggest_collection_use_case_not_hijacked_by_for():
    # "for + 非场景词" 不进 reviews：用途查询留给 research/guides
    assert gap.suggest_collection(_cand("transparent png for stickers")) == "research"
