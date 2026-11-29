"""wiki_search：标题解析（自研 connector）。网络层 mock 到 _http.get_json。"""
from keyword_research.connectors import wiki_search


def _fake(payload, status=200, error=None):
    return {"status": status, "error": error, "json": payload}


def test_resolve_titles_parses_search_hits(monkeypatch):
    monkeypatch.setattr(
        wiki_search._http, "get_json",
        lambda url: _fake({"query": {"search": [
            {"title": "Watch box"}, {"title": "Box (packaging)"},
        ]}}),
    )
    result = wiki_search.resolve_titles("wooden watch box")

    assert result["titles"] == ["Watch box", "Box (packaging)"]
    assert result["count"] == 2
    assert result["status"] == 200


def test_resolve_titles_defensive_on_unexpected_shape(monkeypatch):
    # 响应形状不是预期结构时不抛异常，返回空列表（防御式解析，与本包其他
    # connector 一致——不信任外部 JSON 的形状）
    monkeypatch.setattr(wiki_search._http, "get_json", lambda url: _fake({"foo": 1}))
    result = wiki_search.resolve_titles("anything")

    assert result["titles"] == []
    assert result["error"] == "no results"


def test_resolve_titles_network_failure_returns_status_zero(monkeypatch):
    monkeypatch.setattr(
        wiki_search._http, "get_json",
        lambda url: _fake(None, status=0, error="timed out"),
    )
    result = wiki_search.resolve_titles("x")

    assert result["status"] == 0
    assert result["titles"] == []
    assert result["error"] == "timed out"


def test_resolve_title_returns_first_or_none(monkeypatch):
    monkeypatch.setattr(
        wiki_search._http, "get_json",
        lambda url: _fake({"query": {"search": [{"title": "Only one"}]}}),
    )
    assert wiki_search.resolve_title("q") == "Only one"

    monkeypatch.setattr(wiki_search._http, "get_json", lambda url: _fake({}))
    assert wiki_search.resolve_title("q") is None


def test_cli_exit_codes(monkeypatch, capsys):
    # 有结果 → 0；零结果 → 2（供 cron 判定，不静默成功）
    monkeypatch.setattr(
        wiki_search._http, "get_json",
        lambda url: _fake({"query": {"search": [{"title": "T"}]}}),
    )
    assert wiki_search.main(["some name"]) == 0

    monkeypatch.setattr(wiki_search._http, "get_json", lambda url: _fake({}))
    assert wiki_search.main(["some name"]) == 2
    assert "no results" in capsys.readouterr().out


def test_score_category_context_uses_resolved_title(monkeypatch):
    # 解析成功且过相关性闸门 → 用真实条目标题，如实标 title_source
    from keyword_research.pipeline import score

    monkeypatch.setattr(score.wiki_search, "resolve_title",
                        lambda name, lang="en": "Watch box")
    monkeypatch.setattr(
        score.pageviews, "series",
        lambda article, **k: {"total": 42, "error": None},
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    ctx = score.score_category_context("wooden watch box", {})

    assert ctx["article"] == "Watch box"
    assert ctx["title_source"] == "mediawiki_search"
    assert ctx["status"] == "ok"
    assert "proxy for topic demand" in ctx["note"]


def test_score_category_context_rejects_irrelevant_hit(monkeypatch):
    # 实测过的真实情形：MediaWiki search 对 "Wooden watch box" 首条返回
    # "Red box"（只共享 box）。模糊相关的首条不得采纳——拿无关条目的浏览量
    # 当品类关注度，比 label 猜测更误导。必须回退并标 label_guess。
    from keyword_research.pipeline import score

    monkeypatch.setattr(score.wiki_search, "resolve_title",
                        lambda name, lang="en": "Red box")
    monkeypatch.setattr(
        score.pageviews, "series",
        lambda article, **k: {"total": 999, "error": None},
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    ctx = score.score_category_context("wooden watch box", {})

    assert ctx["article"] == "Wooden_watch_box"  # 回退猜测，不是 Red box
    assert ctx["title_source"] == "label_guess"
    assert "guessed" in ctx["note"]


def test_title_relevant_gate():
    from keyword_research.pipeline import score

    # 覆盖多数内容词 → 认
    assert score._title_relevant("wooden watch box", "Watch box") is True
    assert score._title_relevant("background removal", "Background removal") is True
    # 零共享 / 只共享一个泛词 → 拒
    assert score._title_relevant("background removal", "Photopea") is False
    assert score._title_relevant("wooden watch box", "Red box") is False
    # 空输入一律拒（不拿空串当"完全覆盖"）
    assert score._title_relevant("anything", None) is False
    assert score._title_relevant("   ", "Some Title") is False


def test_score_category_context_falls_back_to_guess(monkeypatch):
    # 解析失败（conftest 兜底即此路径）→ 回退 capitalize 猜测，且标注 label_guess
    from keyword_research.pipeline import score

    monkeypatch.setattr(
        score.pageviews, "series",
        lambda article, **k: {"total": 7, "error": None},
    )
    monkeypatch.setattr(score.usage_ledger, "record_call", lambda *a, **k: False)

    ctx = score.score_category_context("Wooden watch box", {})

    assert ctx["article"] == "Wooden_watch_box"
    assert ctx["title_source"] == "label_guess"
    assert "guessed" in ctx["note"]
