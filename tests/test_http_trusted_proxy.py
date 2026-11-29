"""_http 受信代理开关：默认路径保持上游安全姿态，显式配置才走代理。"""
import urllib.request

from keyword_research.connectors import _http


def _effective_proxies(opener) -> dict:
    """opener 实际生效的代理表（无 ProxyHandler 或空表都算 {}=直连）。

    注：build_opener 会把 ProxyHandler({}) 从 handlers 里丢掉，所以不能断言
    handler 存在性，只能看有效代理配置。"""
    for handler in opener.handlers:
        if isinstance(handler, urllib.request.ProxyHandler):
            return dict(handler.proxies)
    return {}


def _pinned_handlers(opener) -> list:
    return [h for h in opener.handlers
            if isinstance(h, (_http._PinnedHTTPHandler, _http._PinnedHTTPSHandler))]


def test_default_opener_disables_proxy_and_keeps_pinning(monkeypatch):
    # 未配置时必须与上游一致：禁 ambient proxy + pinned handler
    monkeypatch.delenv(_http.TRUSTED_PROXY_ENV, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://ambient.example:8080")  # ambient 不得被采纳

    opener = _http._build_opener(allow_private=False, follow_redirects=True)

    assert _effective_proxies(opener) == {}  # 直连
    assert len(_pinned_handlers(opener)) == 2  # pinning 保留


def test_ambient_proxy_alone_is_not_honored(monkeypatch):
    # 只设 HTTPS_PROXY（本机 zshenv 就是这么设的）不得启用代理——必须显式
    monkeypatch.delenv(_http.TRUSTED_PROXY_ENV, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:31080")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:31080")

    opener = _http._build_opener(allow_private=False, follow_redirects=True)

    assert _effective_proxies(opener) == {}
    assert len(_pinned_handlers(opener)) == 2


def test_trusted_proxy_enables_proxy_and_drops_pinning(monkeypatch):
    # 显式配置：走代理 + 撤 pinned（DNS 移交代理侧后 pinning 无从谈起）
    monkeypatch.setenv(_http.TRUSTED_PROXY_ENV, "http://127.0.0.1:31080")

    opener = _http._build_opener(allow_private=False, follow_redirects=True)

    assert _effective_proxies(opener) == {
        "http": "http://127.0.0.1:31080", "https": "http://127.0.0.1:31080"}
    assert _pinned_handlers(opener) == []  # 走代理时不得再 pin


def test_empty_trusted_proxy_value_falls_back_to_default(monkeypatch):
    # .env.example 里 KEYWORD_RESEARCH_TRUSTED_PROXY= 这种空值必须走默认路径
    monkeypatch.setenv(_http.TRUSTED_PROXY_ENV, "")

    opener = _http._build_opener(allow_private=False, follow_redirects=True)

    assert _effective_proxies(opener) == {}
    assert len(_pinned_handlers(opener)) == 2


def test_redirect_handler_preserved_in_both_paths(monkeypatch):
    # 两条路径都必须保留重定向校验 handler（换 opener 不能顺手丢掉安全组件）
    monkeypatch.delenv(_http.TRUSTED_PROXY_ENV, raising=False)
    direct = _http._build_opener(False, True)
    monkeypatch.setenv(_http.TRUSTED_PROXY_ENV, "http://127.0.0.1:31080")
    proxied = _http._build_opener(False, True)

    for opener in (direct, proxied):
        assert any(isinstance(h, _http._ValidatedRedirectHandler)
                   for h in opener.handlers)
