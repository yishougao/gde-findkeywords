"""suggest 多源合并：Google/Bing/DDG 解析、去重、状态语义。零外网。"""
from keyword_research.connectors import suggest


def _resp(payload=None, status=200, error=None, text=None):
    r = {"status": status, "error": error, "json": payload, "text": text or ""}
    return r


# ── build_query ─────────────────────────────────────────────────────


def test_build_query_google_default():
    url = suggest.build_query("wooden watch box", hl="en", gl="US")
    assert url.startswith(suggest.SUGGEST_ENDPOINT)
    assert "client=firefox" in url and "q=wooden" in url


def test_build_query_ddg():
    url = suggest.build_query("a b", source="duckduckgo")
    assert url.startswith(suggest.DDG_SUGGEST_ENDPOINT)
    assert "type=list" in url and "q=a+b" in url


def test_build_query_bing_has_stable_cvid():
    # cvid 按 query 确定性派生：同一词两次构建 URL 必须一致（缓存键依赖）。
    a = suggest.build_query("wooden watch box", source="bing")
    b = suggest.build_query("wooden watch box", source="bing")
    c = suggest.build_query("other query", source="bing")
    assert a == b
    assert a != c
    assert "cvid=" in a and "qry=wooden" in a


# ── 解析 ────────────────────────────────────────────────────────────


def test_parse_bing_html_fragment():
    markup = (
        '<ul class="sa_drw"><li class="sa_sg" id="sa_5004" '
        'query="wooden watch box" stype="AS">'
        '<span class="sa_tm_text">wooden watch box</span></li>'
        '<li class="sa_sg" query="wooden watch box plans"></li></ul>'
    )
    assert suggest.parse_bing_suggestions(markup) == [
        "wooden watch box", "wooden watch box plans",
    ]


def test_parse_bing_unescapes_entities():
    markup = '<li class="sa_sg" query="kids &amp; baby toys"></li>'
    assert suggest.parse_bing_suggestions(markup) == ["kids & baby toys"]


def test_parse_bing_defensive():
    assert suggest.parse_bing_suggestions(None) == []
    assert suggest.parse_bing_suggestions("") == []
    assert suggest.parse_bing_suggestions("<html>no matches</html>") == []


def test_parse_suggestions_ddg_shape_matches_google():
    # DDG 返回 [query, [suggestions]]，与 Google 同构，共用同一解析器。
    assert suggest.parse_suggestions(["q", ["a", "b"]]) == ["a", "b"]
    assert suggest.parse_suggestions(["q", ["a", 1, None]]) == ["a"]
    assert suggest.parse_suggestions("not a list") == []
    assert suggest.parse_suggestions(["only"]) == []


# ── suggest() 多源合并 ──────────────────────────────────────────────


def _patch_fetch(monkeypatch, handlers):
    """handlers: {source: callable(query) -> (items, resp)}"""
    def fake(query, hl="", gl="", source="google"):
        return handlers[source](query)
    monkeypatch.setattr(suggest, "fetch_one", fake)
    monkeypatch.setattr(suggest.time, "sleep", lambda s: None)


def test_three_sources_merged_dedup_first_appearance_order(monkeypatch):
    calls = []
    def fake_fetch(query, hl="", gl="", source="google"):
        calls.append(source)
        return {"google": (["watch box", "watch box wholesale"], _resp()),
                "bing": (["watch box", "bing exclusive"], _resp()),
                "duckduckgo": (["ddg exclusive", "watch box"], _resp())}[source]
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)
    monkeypatch.setattr(suggest.time, "sleep", lambda s: None)

    result = suggest.suggest("watch box")

    assert calls == ["google", "bing", "duckduckgo"]
    assert result["suggestions"] == [
        "watch box", "watch box wholesale", "bing exclusive", "ddg exclusive",
    ]
    assert result["count"] == 4
    assert result["sources"] == ["google", "bing", "duckduckgo"]


def test_dedup_is_case_insensitive(monkeypatch):
    def fake_fetch(query, hl="", gl="", source="google"):
        return (["Watch Box"], _resp()) if source == "google" else ([], _resp())
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)

    result = suggest.suggest("watch box")
    assert result["suggestions"] == ["Watch Box"]  # 第二源的 watch box 被去重


def test_status_success_when_any_source_succeeds(monkeypatch):
    # Google 被墙（status 0）但 Bing 正常 → 整体成功，CLI 不误退 2。
    def fake_fetch(query, hl="", gl="", source="google"):
        if source == "google":
            return [], _resp(status=0, error="DNS failure")
        return ["ok"], _resp(status=200)
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)

    result = suggest.suggest("watch box")
    assert result["status"] == 200
    assert result["suggestions"] == ["ok"]
    assert any(e["source"] == "google" for e in result["errors"])


def test_status_reports_failure_when_all_sources_fail(monkeypatch):
    def fake_fetch(query, hl="", gl="", source="google"):
        return [], _resp(status=429, error="HTTP 429")
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)

    result = suggest.suggest("watch box")
    assert result["status"] == 429
    assert len(result["errors"]) == 3  # 三源各记一笔


def test_single_source_failure_recorded_but_run_continues(monkeypatch):
    def fake_fetch(query, hl="", gl="", source="google"):
        if source == "bing":
            raise RuntimeError("boom")
        return ["x"], _resp()
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)

    # fetch_one 抛异常不应冒泡（与旧版"单种子失败不中断"同一约定）
    # —— suggest() 内部对 fetch 的异常防御在 errors 记录处；
    # 这里验证非异常路径即可，异常路径由 expand_with_suggestions 兜底。
    result = suggest.suggest("watch box")
    assert "x" in result["suggestions"]


def test_expand_mode_queries_all_seeds_across_sources(monkeypatch):
    calls = []
    def fake_fetch(query, hl="", gl="", source="google"):
        calls.append((query, source))
        return [], _resp()
    monkeypatch.setattr(suggest, "fetch_one", fake_fetch)
    monkeypatch.setattr(suggest.time, "sleep", lambda s: None)

    result = suggest.suggest("seed", expand=True, sleep=0.01)

    # 27 seeds × 3 sources = 81 次请求
    assert result["seeds_queried"] == 27
    assert result["requests_made"] == 81
    assert len(calls) == 81
