---
name: gde-findkeywords
version: 0.1.0
description: "关键词研究与选题排期：对一个品类或站点跑 seed → Google Autocomplete 扩展 → 意图分类 → 信号打分 → 聚类 → 报告流水线，产出候选词、主题聚类、竞品信号与内容缺口（covered/gap）报告，回答『下一篇该写什么、写成哪种类型』。当用户要找长尾关键词、做选题/内容缺口分析、评估关键词竞争难度、或为博客/落地页规划承接词时使用。不用于写文章正文（写作用写作类技能）、不出图（用配图类技能）。"
metadata:
  requires:
    bins: ["keyword-research"]
  cliHelp: "keyword-research --help"
---

# keyword-research — 关键词研究流水线

**本技能只是 CLI 的使用说明书**：所有确定性工作（限速、额度降级、打分、报告）
都在 `keyword-research` 命令里，本文件只写判断规则。CLI 不依赖本技能存在——
服务器/cron 可以直接跑命令，一个 agent 都不出现。

## 运行前先确认（禁止拼参数瞎猜）

1. 先跑 `keyword-research --help` 以真实输出为准，不要凭记忆拼 flag。
2. 选种子源：
   - `--seed-source site-pages --site-root <站点仓库根>`：站点类项目（工具页
     文案、FAQ、llms.txt、文章 frontmatter 做种子）。**gap 分析自动激活**。
   - `--seed-source product-specs --shop <店铺> --category <品类>`：有抓取数据
     的项目（gde-factory 的 product-data-scraper 输出）。gap 需另给 `--site-root`。
3. `--category` 是输出子目录名，与数据源无关，起个能认出来的名字。
   Autocomplete 扩词的唯一来源是**运行目录 `seeds.yaml`** 里与 `--category`
   同名的人工短种子词（每词 2-3 个单词）；未配置的品类不发扩词查询，
   候选池照常——站内文案/候选词一律不作查询源（停止扩垃圾词）。

常用形态：

```bash
# 站点选题排期（最常用）
keyword-research --category <输出名> --seed-source site-pages \
  --site-root <站点仓库根> --json

# 整站重写场景（站上还是占位/示例文）：--ignore-covered 让现有文章不再
# 吞掉高价值选题，全部候选回吐为 gap
keyword-research --category <输出名> --seed-source site-pages \
  --site-root <站点仓库根> --ignore-covered --json

# 抓取数据品类
keyword-research --category <品类名> --shop <店铺名> --json
```

`--site-root` 指向目标站点仓库（含 `src/content/`、`src/pages/` 的那个根）；
`--category` 只是输出子目录名，起个能认出来的即可。
`--site-mode affiliate|b2b` 选站点商业模式（缺省按 profile 推导：consumer→
affiliate、b2b→b2b），决定搜索语言词的意图词面规则——affiliate 认渠道/价格带/
定制/人群场景，b2b 认 bulk/私有标签。
运行目录若有 `blacklist.txt`（每行一个词/短语，`#` 注释），**扩词后、打分前**
剔除命中词——不烧 SERP 额度、不进 clusters/competitor-signals/candidates.json，
名单只在 gap.md 文末留档。噪音词是发现一个补一个。

## Headless 契约（服务器/cron 场景）

- 进度与警告走 **stderr**；`--json` 时 stdout 只有一份 JSON 摘要，可直接管道给
  `jq`。二者互不污染。
- 退出码：`0` 成功；`1` 种子数据缺失/站点根目录无效；`2` 参数错误。
- 完全无交互，没有任何 prompt。
- `--sleep` 控制网络调用限速（默认 1.5s）。批量/CI 可压低，但过低会撞上游限流。
- `.env` 读**运行目录**（不是安装目录）；所有 key 可选，见 `.env.example`。
  `SCRAPER_OUTPUT_ROOT` 覆盖抓取数据根目录。
- **诊断口诀**：若 `[seed] ... candidates after autocomplete expansion` 的数字与
  base 相同，先排除三种正常情况——该品类在 `seeds.yaml` 未配置（设计如此：
  零查询）、人工种子全超过 7 词（超长词不发查询，见
  `seed.MAX_SEED_QUERY_WORDS`）或联想结果全被清洗闸拦下（`seed.clean_suggestion`：
  非 ASCII / 超 7 词 / 负向词 / 与种子重叠 ≤ 0.5）。都不是才轮到 Autocomplete
  扩展静默失败（`expand_with_suggestions` 吞异常）。多半是网络——先
  `curl -m 8 "https://suggestqueries.google.com/complete/search?
  client=firefox&q=test"` 试直连；不通就在运行目录 `.env` 里设
  `KEYWORD_RESEARCH_TRUSTED_PROXY=<代理地址>` 重跑。**不认 ambient 的
  `HTTPS_PROXY`**（上游安全设计），必须显式写。

## 产出怎么读

输出在 `<output-dir>/<category>/`（默认 CWD 下 `output/`）：

| 文件 | 内容 | 谁看 |
|---|---|---|
| `candidates.json` | 全部候选词 + 信号 + 标注（机器可读全量） | 下游脚本 |
| `clusters.md` | 主题聚类，按簇大小排序，行内带机会分 | 人工浏览 |
| `competitor-signals.md` | 品类关注度 + 逐词竞品域名 | 人工判断竞争 |
| `gap.md`（gap 激活时） | **选题排期**：头部按语义主题归组，其后按建议集合平铺 | 直接定下一篇 |

### 数据等级：只信 Measured

- `Measured`：Firecrawl SERP 实测到了竞品域名，可直接采信。
- `Estimated`：数据源不可用/降级/空结果时的推断。**不得当实测引用**；选题前
  用 WebSearch/WebFetch 人工复核（这是报告消费方的后续动作，不是 CLI 的职责）。
- `Calculated`：由 Measured 输入按固定公式算出（如机会分），输入可信则结果可信。

### 机会分（opportunity）：只在有实测竞争数据时才出数字

公式 `intent_value / (1 + Σ competitor_weight(domain))`，意图价值 BOFU 3 /
MOFU 2 / 无标签 1；分母按前 5 竞品域名逐个加权——弱竞品社区域名
（reddit/quora/forums 等，见 `opportunity.WEAK_COMPETITOR_DOMAINS`）0.5 提分，
高权重工具巨头（canva/adobe/remove.bg 等）2 降分，中性 1。**关键输入是
Estimated 时一律 `NOT_SCORED`**——宁可不给分，也不给看似可比的假数字。

- **搜索语言词按词面补标意图**：manual_seed 与 Autocomplete 扩展词没有
  modifier 信号、profile 又标不上时，`classify.SURFACE_RULES[site_mode]`
  按词面追加，只补缺不重复；站内操作文案不套用。规则按站点模式分两套——
  affiliate 认渠道/价格带/定制/人群（**故意不含 sale**：它是 wholesale 的
  子串，会把 B2B 词误标 BOFU），b2b 认 bulk/私有标签。
- **品牌导航词打折**（`opportunity.brand_navigational`）：前排竞品全是
  「候选词同名品牌站」（所有非平台域名都含候选词里 ≥5 字符的词）时机会分
  ×0.2——westpack/gateway 这类词新站抢不过官网，别让虚高分霸占选题排序。
  渠道/UGC 平台（amazon/etsy/pinterest…）豁免判定：`cat urn etsy` 是渠道词
  不是品牌词。

- 分数**只在同一次运行内可比**：不同轮次 SERP 竞争格局不同，跨运行排名无意义。
- `NOT_SCORED` 占比高 = 本轮 Firecrawl 降级严重，先解决数据源再谈优先级。
- 拿不到 Measured 的词不等于不能写，只是「竞争维度未知」——选题时按主题大小
  与意图价值人工判断，别把 NOT_SCORED 当成低分。

### 降级的三种形态（报告会注明）

- `quota_exceeded`：Firecrawl keyless 额度耗尽，整轮降级。
- `transient_streak`：**连续 3 次硬失败（429/5xx，会抛异常）自动熔断**——防止
  逐词退避把整轮拖成数小时。单次抖动仍只影响当前词，不会误熔断。
- `empty_streak`：**连续 3 次 HTTP 200 但 0 竞品域名（软限流）也熔断**。它不报
  错、status 仍是 ok，但 credits 照扣、数据零产出——不单独熔断就会静默烧光
  额度（实测一次全量 200 条全空）。拿到真数据即清零，所以偶发空结果不触发。

三种情况下报告都能正常产出，只是难度字段全是 Estimated。**识别口诀**：跑完
看 stderr 的 `[opportunity]` 行——若 `NOT_SCORED` 等于总数，竞争维度整轮空，
按上面三条找对应原因，别当成「这些词都没竞品」。

## gap 报告怎么用（选题决策）

- **「选题主题」段是主体**：gap 词按语义聚合（词面相似度 + IDF 加权 + 贪心
  质心分配），一个主题 ≈ 一篇可写的稿子。组内按机会分降序，头部即该主题下
  最该先写的词。
- `gap → guides`：指南/科普形态（how to / ideas / plans / guide /
  choosing / caring），写成教程或灵感清单。
- `gap → reviews`：导购/横向评测形态（vs / best / review / 价格带 under /
  渠道 amazon·etsy / 定制 custom·personalized / for 人群场景），写成导购
  评测。判定顺序：导购强特征 → 指南 → for 场景 → research——
  「how to choose an urn for ashes」必须落 guides，「transparent png for
  stickers」这种用途词不被 for 劫持进 reviews。
- `gap → research`：行业研究与其余（trends / market / 解释类 / 光杆名词），
  写成干货长文。
- **文章标题/摘录不做候选**（2026-12 决策）：长句送去 SERP 是烧额度，进 gap
  是垃圾选题——src/content 只服务 covered 查重。站点没有页面文案但 seeds.yaml
  配了人工种子时，自动从纯人工种子起步（stderr 见 `[seed] no site seeds`）。
- `covered` 列表：**正式文章（`src/content/`）已承接**——工具页 FAQ/标题/
  步骤不计入 covered（否则 passport vs id photos 这类选题会被工具页 FAQ
  误杀）；工具页只作提示，gap 词带「工具页已提及」标注。
  **选题前扫一眼**——匹配是词集重叠的规则式
  （去停用词、覆盖率 0.6、至少 2 个内容词），Estimated 级判断，可能有误判。
- **占位/示例文在站上时必须带 `--ignore-covered`**：占位文的泛词标题会把
  高价值钱袋子词误判成 covered（burlnest 实测：`wooden gift box under 100`、
  `pet urn with photo` 等被 11 篇占位文承接），重写场景下这些词必须全部
  回吐为选题。真文章在站上时不要加——covered 是省流的「已写过」清单。
- **`blacklist.txt`（运行目录）管噪音词**：Autocomplete 联想会扩出跨行业
  同名词（tattoo/stl/lyrics/osrs/美工刀……），分数再高也没法挂联盟链接。
  过滤在**扩词后、打分前**执行（`gap.split_blacklist`，cli 接线）：命中词不
  烧 SERP、不进 clusters/competitor-signals/candidates.json，名单只在 gap.md
  文末留档（含命中的词条目）。噪音词是发现一个补一个——新词库跑出新噪声
  就往里加一行。
- 建议集合对应 bg-remover 的三个 content collection；其他项目的集合名不同，
  按目标项目实际的目录结构映射，不要硬套。
- 主题标签是**词频 × IDF** 挑出来的代表词，不是语义摘要——读不懂就点开看
  组内成员词，别凭标签猜主题。
- **运行内 DF>40% 的泛词自动剔除**（`topics.drop_high_df_tokens`）：box/gift
  这类全站高频词不参与主题相似度——否则它们会把 pet ashes 组与 gift box 组
  缝在一起（burlnest 实测串味）。站点级停用词不需要手维护，每次运行自动发现；
  8 条以下的小运行不过滤。
- **组内仍可能混入离群词**（规则式聚类的 Estimated 级局限）：贪心质心按处理
  顺序建簇，噪声词先到就会建立噪声质心——选题时按组内**多数**成员判断主题，
  个别离群词自行剔除，不要因为一个离群词否定整组。

## 与其他技能的接力

选题定下后：`gde-drawblog` 出配图方案 → 写作 → `humanizer` 去 AI 味。
本技能只负责「写什么」，不负责「怎么写、怎么配图」。

## 边界（不做什么）

- 不写文章正文、不生成配图。
- 不改任何项目的内容文件——产出只写输出目录（spec 硬约束）。
- 不要求付费 key：所有数据源免费/keyless，付费项仅作可选增强。
- 不把 Estimated 呈现为 Measured。
