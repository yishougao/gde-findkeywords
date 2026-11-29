# Vendor 溯源记录

## 上游仓库
- URL: https://github.com/aaron-he-zhu/aaron-marketing-skills
- License: Apache-2.0（见上游仓库根 `LICENSE` 全文；本仓库不重复整份许可证文本，vendored 文件保留原始 module docstring 不删减）
- Vendor 基准 commit: `ffc7fd5441ae8e3e58e9b5809dc89009436f55fd`（2026-08-18 拉取时该仓库 `main` 分支 HEAD）
- 上游原始路径前缀：`scripts/connectors/`

## Vendored 文件清单

本地路径均相对 `src/keyword_research/`（本仓库 src 布局，原 gde-factory 为平铺）。

| 本地路径 | 上游路径 | 说明 |
|---|---|---|
| `connectors/_loader.py` | `scripts/connectors/_loader.py` | 共享 sibling 模块加载器；**未在 proposal.md 的目录草图中列出，是 vendor 时通过读源码发现的隐藏必需依赖**（见 `_ALLOWED_CONNECTOR_SIBLINGS = {"_http", "robots"}`） |
| `connectors/_http.py` | `scripts/connectors/_http.py` | 共享 HTTP helper，所有需要网络的 connector 依赖；**有本地改动，见下节** |
| `connectors/robots.py` | `scripts/connectors/robots.py` | robots.txt 解析，`firecrawl.py` 的 scrape/crawl/map 预检依赖 |
| `connectors/suggest.py` | `scripts/connectors/suggest.py` | Google 自动补全（keyless，非官方接口） |
| `connectors/firecrawl.py` | `scripts/connectors/firecrawl.py` | Firecrawl SERP 采样（keyless 免费额度 ~1000 credits/月） |
| `connectors/pageviews.py` | `scripts/connectors/pageviews.py` | Wikipedia 关注度信号（keyless） |
| `connectors/schema_lint.py` | `scripts/connectors/schema_lint.py` | JSON-LD 结构化数据校验（keyless，本地计算为主） |
| `connectors/psi.py` | `scripts/connectors/psi.py` | PageSpeed Insights（keyless 可用，建议配 key 提高限额） |
| `connectors/openpagerank.py` | `scripts/connectors/openpagerank.py` | 域名权威度（需要免费 key，optional） |
| `connectors/sitemap.py` | `scripts/connectors/sitemap.py` | sitemap/llms.txt 解析（keyless） |
| `connectors/onpage.py` | `scripts/connectors/onpage.py` | 单页 on-page SEO 提取（keyless） |
| `connectors/linkgraph.py` | `scripts/connectors/linkgraph.py` | 内链图分析（纯本地计算，无网络 I/O） |

## 本地改动（相对 vendor 基准 commit）

改前必读：这些是对 vendored 文件的实质偏离，升级上游时要重新应用。

### `connectors/_http.py` — 受信代理开关（2026-11-29）

- **动机**：上游在 `get()` 里硬编码 `ProxyHandler({})` 禁 ambient proxy（DNS
  pinning 需进程内解析）。本机网络下 `suggestqueries.google.com` 被 DNS 污染
  （解析到 69.63.184.30，直连 SYN_SENT 永久挂起），Autocomplete 扩展静默
  产出 0 条，流水线看似跑通实则扩展阶段全废。
- **改动**：抽出 `_build_opener()`；默认路径与上游逐字一致（禁 proxy +
  pinned handlers）。仅当显式设置 `KEYWORD_RESEARCH_TRUSTED_PROXY` 时改走该
  代理并撤掉 pinned handler（DNS 移交代理侧后 pinning 无从谈起）。
- **为什么不直接认 `HTTPS_PROXY`**：保持上游默认安全姿态——ambient proxy
  对上游是不可信输入，必须显式配置才启用。上游注释本就写了
  "higher-tier integrations can configure their own trusted proxy"，本改动
  是给该逃生口接线。
- **连带**：`import os` 提到模块顶部（原文件未 import os）。

### `pipeline/score.py` — 429 熔断（自研文件，非 vendor，记此备查）

连续 `TRANSIENT_STREAK_LIMIT=3` 次瞬时失败即熔断整轮。动机：Firecrawl 429
限流时带 `Retry-After: 30`，单候选词实测 62s（`_http` 退避）+ `_errors` 重试
≈125s，85 词整轮要 ~3 小时。见该常量处注释。

## 不做自动化上游同步
没有 CI job 拉取上游更新。副业模式下人工按需检查是否需要拉取上游修复即可（见 open 阶段 design.md Decisions #3）。

## 已知与本次实现相关的上游行为细节（vendor 时核实）
- `firecrawl.py` 的 `call()` 把 HTTP 401/402 解读为"要求认证/额度"（keyless 免费层用尽），不是 429；429/5xx 由 `_http.py` 内部先做退避重试，重试后仍失败才会体现在返回值里，属于瞬时错误类别。见 `connectors/_errors.py` 的分类实现。
- `pageviews.py` 需要精确的 Wikipedia 条目标题，上游文档建议先用 `kg.py reconcile` 解析——`kg.py` 不在本次 vendor 范围内，因此 `pipeline/score.py` 按品类整体调用一次 `pageviews.series()`，不逐条候选词调用。
