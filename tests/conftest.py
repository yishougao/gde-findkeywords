"""全局测试约定：测试零真实网络。

本包的网络出口都在 connectors/_http，测试一律 mock 到 connector 层。
score_category_context 有两个网络调用点（wiki_search 标题解析 + pageviews
序列），逐个 mock 容易漏——标题解析是后加的，漏了它测试会直连维基百科，
在无外网/被墙环境下整个套件挂死（真实发生过）。

注意：必须替换 score 模块命名空间里的 wiki_search 引用，而不是 patch
wiki_search 模块的属性——后者是同一个模块对象，会污染所有直接测试
wiki_search 本身的用例。替换成 stub 后，wiki_search 模块保持原样。

stub 的 resolve_title 返回 None（解析失败，最常见的真实情形：品类标签不是
任何条目名，回退 label_guess 路径）。需要断言解析成功行为的测试自己再
monkeypatch，不受此影响。
"""
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _no_real_wiki_search(monkeypatch):
    from keyword_research.pipeline import score

    monkeypatch.setattr(
        score, "wiki_search",
        SimpleNamespace(resolve_title=lambda name, lang="en": None),
    )


@pytest.fixture(autouse=True)
def _no_paid_serp_key(monkeypatch):
    """测试绝不烧付费额度：仓库根 .env 的 SERPER_API_KEY 强制置空。

    不能用 delenv——cli.main 的 load_env_file 会在 key 缺席时从 .env 重新
    注入；置空字符串让 load_env_file 跳过（已存在的 env 优先），score 侧
    `os.environ.get(...) or None` 得到 None → 走 Firecrawl（测试已 mock）。
    需要验证 Serper 路径的测试自己 setenv 覆盖。"""
    monkeypatch.setenv("SERPER_API_KEY", "")


@pytest.fixture(autouse=True)
def _no_searxng_url(monkeypatch):
    """SEARXNG_URL 同样强制置空：cli.main 的 load_env_file 会从 .env 注入，
    置空让 is_configured() 得到 False → 走测试已 mock 的 Firecrawl 路径，
    绝不直连自托管实例。需要验证 SearXNG 路径的测试自己 setenv 覆盖。"""
    monkeypatch.setenv("SEARXNG_URL", "")
