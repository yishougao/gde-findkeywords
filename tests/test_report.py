import json
from keyword_research.pipeline import report


def _sample_candidates():
    return [
        {
            "text": "wooden watch box 300pcs moq wholesale", "category": "wooden watch box",
            "source_dimension": "moq", "source_value": "300pcs", "occurrence_count": 28,
            "modifier": "wholesale", "is_expansion": False,
            "intent_tags": ["BOFU"], "geo_friendly": False,
            "difficulty_label": "Measured",
            "signals": {"firecrawl": {"status": "ok", "competitor_domains": ["a.com"]}},
            "cluster_key": "wooden watch box::moq::300pcs",
        },
        {
            "text": "how to customize a wooden watch box logo", "category": "wooden watch box",
            "source_dimension": "service", "source_value": "OEM.ODM", "occurrence_count": 27,
            "modifier": None, "is_expansion": True,
            "intent_tags": ["MOFU"], "geo_friendly": True,
            "difficulty_label": "Estimated",
            "signals": {"firecrawl": {"status": "quota_exceeded"}},
            "cluster_key": "wooden watch box::service::OEM.ODM",
        },
    ]


def _sample_clusters(candidates):
    return [
        {"cluster_key": "wooden watch box::moq::300pcs", "cluster_label": "wooden watch box · 300pcs",
         "candidates": [candidates[0]]},
        {"cluster_key": "wooden watch box::service::OEM.ODM", "cluster_label": "wooden watch box · OEM.ODM",
         "candidates": [candidates[1]]},
    ]


def test_write_report_creates_three_files(tmp_path):
    candidates = _sample_candidates()
    clusters = _sample_clusters(candidates)
    context = {"status": "ok", "source": "Wikimedia Pageviews", "total_views": 1000, "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)

    category_dir = tmp_path / "wooden-watch-box"
    assert (category_dir / "candidates.json").exists()
    assert (category_dir / "clusters.md").exists()
    assert (category_dir / "competitor-signals.md").exists()

    written = json.loads((category_dir / "candidates.json").read_text(encoding="utf-8"))
    assert len(written) == 2
    assert written[0]["difficulty_label"] == "Measured"


def test_clusters_md_flags_estimated_for_manual_review(tmp_path):
    candidates = _sample_candidates()
    clusters = _sample_clusters(candidates)
    context = {"status": "not_found", "source": "Wikimedia Pageviews", "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)
    content = (tmp_path / "wooden-watch-box" / "clusters.md").read_text(encoding="utf-8")

    assert "300pcs moq wholesale" in content
    assert "建议人工用 WebSearch/WebFetch 复核" in content


def test_competitor_signals_notes_full_run_degradation(tmp_path):
    # spec Requirement 5：Firecrawl 整轮降级时，报告必须在人工审核实际会看的
    # markdown 里注明"这个数据源本次不可用"，而不是只在 candidates.json 里
    # 留一个 status 字段、markdown 渲染成一个空标题——那跟"查了但没查到"没法
    # 区分。
    candidates = [
        {
            "text": "wooden watch box 300pcs moq wholesale", "category": "wooden watch box",
            "source_dimension": "moq", "source_value": "300pcs", "occurrence_count": 28,
            "modifier": "wholesale", "is_expansion": False,
            "intent_tags": ["BOFU"], "geo_friendly": False,
            "difficulty_label": "Estimated",
            "signals": {"firecrawl": {"status": "quota_exceeded"}},
            "cluster_key": "wooden watch box::moq::300pcs",
        },
        {
            "text": "how to customize a wooden watch box logo", "category": "wooden watch box",
            "source_dimension": "service", "source_value": "OEM.ODM", "occurrence_count": 27,
            "modifier": None, "is_expansion": True,
            "intent_tags": ["MOFU"], "geo_friendly": True,
            "difficulty_label": "Estimated",
            "signals": {"firecrawl": {"status": "quota_exceeded"}},
            "cluster_key": "wooden watch box::service::OEM.ODM",
        },
    ]
    clusters = _sample_clusters(candidates)
    context = {"status": "not_found", "source": "Wikimedia Pageviews", "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)
    content = (tmp_path / "wooden-watch-box" / "competitor-signals.md").read_text(encoding="utf-8")

    assert "unavailable for this entire run" in content


def test_competitor_signals_no_degradation_note_on_partial_success(tmp_path):
    # 部分候选词降级（有的 ok 有的 quota_exceeded）不算"整轮不可用"，不应该
    # 出现这条整轮降级提示，正常的逐候选词域名列表照常渲染。
    candidates = _sample_candidates()  # 一条 ok + 一条 quota_exceeded
    clusters = _sample_clusters(candidates)
    context = {"status": "ok", "source": "Wikimedia Pageviews", "total_views": 1, "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)
    content = (tmp_path / "wooden-watch-box" / "competitor-signals.md").read_text(encoding="utf-8")

    assert "unavailable for this entire run" not in content
    assert "a.com" in content


def test_snapshot_by_default_into_timestamped_history_dir(tmp_path):
    import datetime as dt

    candidates = _sample_candidates()
    clusters = _sample_clusters(candidates)
    context = {"status": "ok", "source": "Wikimedia Pageviews", "total_views": 1, "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)
    hist = tmp_path / "wooden-watch-box" / "history"
    snap_dirs = list(hist.iterdir())
    assert len(snap_dirs) == 1
    # 时间戳目录（<date>_<HHMMSS>），同一天多次运行不会互相覆盖
    stamp = snap_dirs[0].name
    assert stamp.startswith(dt.date.today().strftime("%Y%m%d") + "_")
    assert (snap_dirs[0] / "candidates.json").exists()
    assert (snap_dirs[0] / "clusters.md").exists()
    assert (snap_dirs[0] / "competitor-signals.md").exists()


def test_snapshot_false_skips_history_dir(tmp_path):
    candidates = _sample_candidates()
    clusters = _sample_clusters(candidates)
    context = {"status": "ok", "source": "Wikimedia Pageviews", "total_views": 1, "note": "n/a"}

    report.write_report(
        "wooden-watch-box", candidates, clusters, context, snapshot=False, output_root=tmp_path
    )
    assert not (tmp_path / "wooden-watch-box" / "history").exists()
    # 顶层镜像照常写
    assert (tmp_path / "wooden-watch-box" / "candidates.json").exists()


def test_same_day_runs_get_distinct_history_dirs(tmp_path, monkeypatch):
    # 时间戳精确到秒：同一秒内两次运行也必须落到不同目录，不互相覆盖
    import datetime as dt

    stamps = iter([
        dt.datetime(2026, 12, 1, 10, 0, 0),
        dt.datetime(2026, 12, 1, 10, 0, 1),
    ])

    class _FakeDatetime:
        @classmethod
        def now(cls):
            return next(stamps)

    import types
    monkeypatch.setattr(report, "dt", types.SimpleNamespace(datetime=_FakeDatetime))

    candidates = _sample_candidates()
    clusters = _sample_clusters(candidates)
    context = {"status": "ok", "source": "Wikimedia Pageviews", "total_views": 1, "note": "n/a"}

    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)
    report.write_report("wooden-watch-box", candidates, clusters, context, output_root=tmp_path)

    hist = tmp_path / "wooden-watch-box" / "history"
    names = sorted(p.name for p in hist.iterdir())
    assert names == ["20261201_100000", "20261201_100001"]
