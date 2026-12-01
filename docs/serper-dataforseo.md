# 付费数据源：Serper / DataForSEO 注册与选型

> 目的：扩充数据源，与现有免费源对比使用（见 §2 对比表）。
> 拿到 API Key 后填 `.env`（见 §3）。

## 1. 注册

| 服务 | 地址 | 是否注册 | 注册邮箱 | 免费额度 | API Key |
|---|---|---|---|---|---|
| **Serper**（当下首选） | <https://serper.dev/> | ✅ 已注册（2026-11-30） | gaoyishou@gmail.com | 注册送 **2,500 次** | 已填 `.env`（`SERPER_API_KEY`） |
| **DataForSEO**（备用） | <https://dataforseo.com/> | ⬜ 暂不注册 | — | 按量计费 | — |

**Serper 注册步骤**：用 Google 账号或邮箱注册 → 后台 **API Key** 页面直接复制密钥 → 填进 `.env` 的 `SERPER_API_KEY=`（见 §3）。

**DataForSEO 定位**：以后需要**精准搜索量**、**反查竞品词库**时再启用，当前不注册也行（Serper 够用）。

## 2. 与现有数据源对比

| 数据源 | 类型 | 拿什么 | 额度/成本 | 现状 |
|---|---|---|---|---|
| Google/Bing/DDG Autocomplete | **免费 keyless** | 扩词联想（长尾问法） | 无限（带缓存+限速） | ✅ 已接入（三源合并） |
| SearXNG 自托管 | **免费自托管** | SERP 有机结果（竞品域名采样） | 无限（自己的 VPS） | ✅ 已接入 score（**回退链第 2 级**：Serper 额度耗尽后接手） |
| Firecrawl | 免费 keyless | SERP 竞品域名 | ~1000 credits/月 | ✅ 已接入，**实测 3 次空结果即熔断** |
| Open PageRank | 免费 key（注册） | 域名权威度 | 免费额度 | ✅ 已接入 |
| Wikipedia Pageviews | **免费 keyless** | 品类关注度 | 无限 | ✅ 已接入 |
| **Serper** | **付费（含 2,500 免费）** | **Google SERP 真实结果** | 免费送 2,500 次，之后按次 | ✅ **已接入 score**（key 优先，未配置回退 Firecrawl） |
| **DataForSEO** | **付费** | **精准搜索量、竞品词库反查** | 按量计费 | ⬜ 备用，暂不注册 |

### 关键差异

- **免费源的短板**（本轮真实跑暴露的）：
  - Firecrawl keyless 软限流熔断 → 200 词全 `Estimated`、机会分全 `NOT_SCORED`
  - Autocomplete 只有"联想词"，**没有搜索量、没有竞品格局**
- **Serper 补什么**：直接拿 Google SERP 前 N 条真实结果（比 Firecrawl 稳定，2500 次免费额度解当前燃眉之急）
- **DataForSEO 补什么**：搜索量（Volume）、竞品词库反查——这是所有免费源都给不了的，等真需要精准数据时再上

### 选型结论

1. **先 Serper**：2,500 免费额度 + SERP 数据，能解 Firecrawl 熔断问题
2. **SearXNG 已接入**（`SEARXNG_URL` 配置后进回退链：Serper 额度耗尽 → SearXNG 接手 → 实例不可达再退 Firecrawl）
3. **DataForSEO 缓上**：等有"精准搜索量"需求（如选题要按 Volume 排序）再注册付费

## 3. 拿到 Key 后怎么填

在项目根目录 `.env`（已 gitignore，不入库）追加：

```bash
SERPER_API_KEY=你的密钥
```

同时可补进 `.env.example`（带注释，供以后协作者参考）：

```bash
# Serper Google SERP API（付费，注册送 2500 次免费额度）：https://serper.dev/
# 配置后 score 阶段用真实 SERP 结果替代/补充 Firecrawl，解 keyless 限流熔断。
SERPER_API_KEY=
```

> ✅ **接入完成**：`connectors/serper.py` + `score.py` 的 Serper 优先路径。
> `.env` 配置 `SERPER_API_KEY` 后，score 逐词查 Serper（信号写
> `signals["serper"]`）；未配置自动回退 Firecrawl keyless，不影响运行。
> 响应缓存在 `.cache/`（TTL 内重跑零扣额度）。额度耗尽（401/402/403）时
> 与 Firecrawl 同款熔断降级，报告照常产出。

## 4. 注意

- 三者都是**逐项目 `.env` 配置**，不写 shell 全局（与 `KEYWORD_RESEARCH_TRUSTED_PROXY` 同一约定）
- 免费源永远优先用满——spec 纪律：**不得要求付费才能跑基本功能**；付费源是增强，缺失时自动降级
