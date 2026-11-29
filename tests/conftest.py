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
