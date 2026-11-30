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

### `connectors/_http.py` — 受信代理开关（2026-11-29）+ 本地缓存/抖动退避（2026-11-30）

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

**2026-11-30 追加（Phase 1&2）**：

- **opt-in 本地缓存**：`get()` 新增 `cache_connector=None` 参数（默认 None
  = 行为与上游逐字一致）。传入后同 (connector, url) 在 TTL 内读本地 SQLite
  （见自研 `_cache.py`）；仅无 body 的 GET 请求参与，仅缓存无错误的 2xx
  非截断响应，命中带 `from_cache: True`。POST/错误响应绝不缓存。
  `_cache` 通过按路径读源码 exec 懒加载（`_load_cache_module`）——
  `_http.py` 会被 `_loader` 单文件加载、还会在 `get_hard_deadline` 的 spawn
  子进程里重新 exec，两种场景都不能用相对导入。
- **429/5xx 带抖动指数退避**：原实现只重试 429/503 且退避无抖动
  （`(2**attempt)*2`，多客户端同步重试会踩踏）。现改为
  `429 or 500<=status<=599` 全部重试，退避加 `random.uniform(0, base)`
  抖动；Retry-After 仍是下限、`max_retry_after` 仍是上限（原有语义不变）。
- **连带 import**：`base64`、`random` 提到模块顶部。

### `pipeline/score.py` — 三种熔断 + 标题解析（自研文件，非 vendor，记此备查）

- **429 硬限流熔断**（`TRANSIENT_STREAK_LIMIT=3`）：连续瞬时失败即熔断整轮。
  动机：Firecrawl 429 限流时带 `Retry-After: 30`，单候选词实测 62s（`_http`
  退避）+ `_errors` 重试 ≈125s，85 词整轮要 ~3 小时。
- **软限流熔断**（`EMPTY_STREAK_LIMIT=3`）：连续「HTTP 200 但 0 竞品域名」
  同样熔断。动机：这种形态不报错、status 仍是 ok、credits 照扣，实测一次全量
  跑 200 条全空——不单独设熔断就会静默烧光额度。与硬限流判据完全分开：
  前者接异常，后者数空结果；拿到真数据即清零，偶发空不触发。
  已知取舍（见常量处注释）：上游若改响应结构导致解析失败，会被误判为软限流
  而提前熔断——但那时本来也拿不到数据，提前止损优于跑完全程一无所获。
- **额度熔断**（`quota_exceeded`，401/402）：原版已有，第一次就整轮降级。
- **标题解析**：`score_category_context` 原来拿品类标签直接 capitalize 猜
  Wikipedia 条目名（猜不中就 not_found）。现改为先经 `wiki_search` 解析、
  再过 `_title_relevant` 相关性闸门（覆盖标签过半内容词才采纳），不过则回退
  原猜测并如实标 `title_source`。闸门存在的原因：MediaWiki search 是模糊相关
  排序而非精确匹配，实测 "Wooden watch box" 首条是 "Red box"、"background
  removal" 首条是 "Photopea"——盲取首条等于拿无关条目冒充品类关注度。

### `pipeline/report.py` — 软限流说明分支（自研，记此备查）

`_soft_rate_limited()`：原有两条整轮降级说明都以 `"ok" not in statuses` 为
前提，接不住软限流（status 全是 ok）。补的第三分支要求「有 skipped + 所有
尝试过的 ok 都是 0 域名」——只在整轮零产出时才注明，正常空结果与混合情形
保持沉默，避免把「这批词真没竞品」误报成限流。

### `connectors/suggest.py` — 多源扩词（2026-11-30，Phase 1&2）

- **动机**：单源 Google 被墙/限流时扩词阶段整体静默失败（VENDOR.md 顶部
  记录过的实际故障）。新增 Bing、DuckDuckGo 两个免费联想源合并去重。
- **改动**：
  - `build_query`/`fetch_one` 增加 `source` 参数（google/bing/duckduckgo）。
    DDG 与 Google 同构（`[query, [suggestions]]`）共用解析器；Bing 无官方
    JSON 端点，`AS/Suggestions` 返回 HTML 片段，用正则提取 `query="..."`
    属性（`parse_bing_suggestions`，HTML 实体反转义）。Bing 的 `cvid` 必需，
    用 `uuid5(query)` 确定性派生——随机 uuid4 会让缓存键永远 miss。
  - `suggest()` 遍历 seeds × sources，按首次出现顺序合并去重；`status`
    语义改为**任一源 2xx 即成功**（单源被墙不拖垮整体），`errors` 逐笔
    记录 `source`。返回结构是旧结构的超集（新增 `sources`/`requests_made`）。
  - fetch 异常兜底：单源抛异常记入 errors 并继续（与旧行为一致）。
  - 所有请求走 `cache_connector="suggest"` 接入本地缓存。
- **WARNING_TEXT** 同步扩展为三源提示。

## 本次新增的自研文件（非 vendor，无上游对应物）

| 文件 | 职责 |
|---|---|
| `connectors/_cache.py` | 本地 SQLite 响应缓存（stdlib sqlite3，TTL 默认 14 天，env `KW_CACHE_TTL_DAYS`/`KW_CACHE_DB` 可调）。`_http.get()` 经 `cache_connector` 参数 opt-in 接入 |
| `connectors/serp_searxng.py` | 自托管 SearXNG SERP 采样（`SEARXNG_URL` env，`/search?format=json`，前 N 条有机结果提取）。免费替代/补充 Firecrawl 的竞品信号；对 loopback 地址显式 `allow_private=True`（仅对 env 配置放宽，见模块 docstring） |
| `connectors/wiki_search.py` | MediaWiki list=search 标题解析（keyless）。**思想**取自上游 `kg.py` 的「名字→条目标题」能力，但只取这一件事自研实现——上游 kg.py 是 Wikidata/SPARQL/reconcile 全家桶（433 行），本工具用不上，整搬会引入用不到的表面积 |
| `pipeline/opportunity.py` | 机会分。**思想**取自内容营销方法论的 `Opportunity = (Volume × Intent Value) / Difficulty` 与 NOT_SCORED 规则；**公式按本工具信号集重实现**（无 Volume，改用意图价值 ÷ 实测竞品域数），见该模块 docstring |
| `pipeline/topics.py` | 语义主题聚合。**思想**取自 ZensInk `keyword_cluster` 的 IDF 加权 + 贪心质心（防单链 chaining）；分词复用本包 `textnorm`，阈值与标签算法自定 |
| `pipeline/textnorm.py` | 分词 + 停用词的唯一出处（gap 与 topics 共用，防两阶段口径不一致） |

以上四项均为「参考思想、自研实现」：不含上游代码，故不进上表 vendor 清单；
思想来源在此留档以便追溯，运行时不依赖任何外部项目。

## 不做自动化上游同步
没有 CI job 拉取上游更新。副业模式下人工按需检查是否需要拉取上游修复即可（见 open 阶段 design.md Decisions #3）。

## 已知与本次实现相关的上游行为细节（vendor 时核实）
- `firecrawl.py` 的 `call()` 把 HTTP 401/402 解读为"要求认证/额度"（keyless 免费层用尽），不是 429；429/5xx 由 `_http.py` 内部先做退避重试，重试后仍失败才会体现在返回值里，属于瞬时错误类别。见 `connectors/_errors.py` 的分类实现。
- `pageviews.py` 需要精确的 Wikipedia 条目标题，上游文档建议先用 `kg.py reconcile` 解析——`kg.py` 不在本次 vendor 范围内，因此 `pipeline/score.py` 按品类整体调用一次 `pageviews.series()`，不逐条候选词调用。
