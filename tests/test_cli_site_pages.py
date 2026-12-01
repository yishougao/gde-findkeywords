"""CLI 的 site-pages 分发：种子源切换、profile 自动推导、退出码与 --json 摘要。
网络层全 mock（suggest 空扩展、firecrawl 额度耗尽练降级、pageviews 未命中）。"""
import json

from keyword_research import cli
from keyword_research.pipeline import score
from tests.test_site_seeds import fixture_site  # noqa: F401  复用夹具站点


def _mock_network(monkeypatch, tmp_path):
    from keyword_research.connectors._errors import QuotaExceededError

    monkeypatch.setattr(cli, "CALL_SLEEP_SECONDS", 0)
    monkeypatch.setattr(cli.suggest, "suggest", lambda q, **k: {"suggestions": []})

    def fake_firecrawl(query, limit=5):
        raise QuotaExceededError("simulated quota exhaustion")

    monkeypatch.setattr(score, "firecrawl_search", fake_firecrawl)
    monkeypatch.setattr(score.pageviews, "series",
                        lambda a, **k: {"total": 0, "error": "no data"})
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)
    monkeypatch.setattr(score, "LEDGER_PATH", tmp_path / ".usage-ledger.json")


def test_run_site_pages_end_to_end(fixture_site, tmp_path, monkeypatch):
    _mock_network(monkeypatch, tmp_path)

    code = cli.run(
        "unused-shop", "shedbg",
        output_root=tmp_path, seed_source="site-pages", site_root=fixture_site,
    )

    assert code == 0
    candidates = json.loads(
        (tmp_path / "shedbg" / "candidates.json").read_text(encoding="utf-8")
    )
    assert len(candidates) > 10
    # consumer profile 生效：FAQ 问句带 GEO 标记
    assert any(c["geo_friendly"] for c in candidates)
    # 每条种子保留了站点来源文件（追溯性穿过整条流水线）
    assert all(c.get("source_file") for c in candidates)
    assert (tmp_path / "shedbg" / "clusters.md").exists()


def test_run_site_pages_missing_root_returns_1(tmp_path, monkeypatch):
    _mock_network(monkeypatch, tmp_path)

    code = cli.run(
        "unused-shop", "x", output_root=tmp_path,
        seed_source="site-pages", site_root=tmp_path / "absent",
    )

    assert code == 1
    assert not (tmp_path / "x").exists()  # 失败不落任何输出


def test_json_summary_reports_counts(fixture_site, tmp_path, monkeypatch, capsys):
    _mock_network(monkeypatch, tmp_path)

    exit_code = cli.main([
        "--category", "shedbg",
        "--seed-source", "site-pages", "--site-root", str(fixture_site),
        "--output-dir", str(tmp_path), "--json",
    ])

    assert exit_code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    assert summary["candidate_count"] > 0
    assert summary["output_dir"].endswith("shedbg")
    assert summary["seed_source"] == "site-pages"


def test_manual_seed_fallback_when_site_has_no_seeds(tmp_path, monkeypatch):
    # 整站重写场景：站点没有页面文案（文章也不做候选），seeds.yaml 配了
    # 人工种子 → 纯人工种子起步，不报错
    _mock_network(monkeypatch, tmp_path)
    site = tmp_path / "empty-site"
    site.mkdir()
    run_dir = tmp_path / "run-dir"
    run_dir.mkdir()
    (run_dir / "seeds.yaml").write_text(
        "fallback-cat:\n  - pet urn\n  - cat urn\n", encoding="utf-8")
    monkeypatch.chdir(run_dir)

    code = cli.run(
        "unused-shop", "fallback-cat",
        output_root=tmp_path / "out", seed_source="site-pages",
        site_root=site,
    )

    assert code == 0
    candidates = json.loads(
        (tmp_path / "out" / "fallback-cat" / "candidates.json").read_text(
            encoding="utf-8")
    )
    texts = {c["text"] for c in candidates}
    assert {"pet urn", "cat urn"} <= texts


def test_no_seeds_anywhere_still_exits_1(tmp_path, monkeypatch):
    # 站点无文案 + seeds.yaml 未配置该品类 → 保持报错（退出码 1）
    _mock_network(monkeypatch, tmp_path)
    site = tmp_path / "empty-site-2"
    site.mkdir()
    run_dir = tmp_path / "run-dir-2"
    run_dir.mkdir()
    monkeypatch.chdir(run_dir)

    code = cli.run(
        "unused-shop", "unknown-cat",
        output_root=tmp_path / "out2", seed_source="site-pages",
        site_root=site,
    )
    assert code == 1
