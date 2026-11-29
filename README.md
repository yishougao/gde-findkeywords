# gde-findkeywords

关键词研究流水线（CLI + 技能包）：seed → Google Autocomplete 扩展 → 意图分类 →
信号打分 → 聚类 → 报告，可选内容缺口分析。产出只写输出目录，绝不碰任何项目的
`src/content/`。

核心纪律（沿用 gde-factory 原版 spec）：

- 候选词必须可追溯到真实数据源（产品规格值 / 站点页面），不得以泛热门词为唯一来源。
- 每条指标标注 `Measured` / `Estimated`，不把推断冒充实测。
- 免费/keyless 数据源优先；额度耗尽自动降级，不硬失败。

## 安装与运行

```bash
# 开发态直接跑（不安装）
uv run --extra dev pytest -q          # 测试
uv run keyword-research --category wooden-watch-box --help

# 装成全局命令（服务器/cron 场景）
uv tool install .
keyword-research --category wooden-watch-box --json

# 改完代码重装：若 uv 复用了旧 wheel（装完 grep 不到新符号），加 --no-cache
uv tool install --force --no-cache .
```

`.env` 读运行目录（见 `.env.example`，所有 key 可选）；抓取数据根目录用
`SCRAPER_OUTPUT_ROOT` 覆盖（默认本机 gde-factory 的 product-data-scraper 输出）。

**网络受限环境**（如 DNS 污染导致 suggestqueries.google.com 不可达）：显式设
`KEYWORD_RESEARCH_TRUSTED_PROXY=http://127.0.0.1:31080`。默认直连并保留
目的地 pinning（上游安全设计），不认 ambient 的 `HTTPS_PROXY`——用代理必须
写进 `.env` 或进程 env，理由见 `VENDOR.md` 本地改动节。

## Headless 约定

- 进度/警告走 stderr；`--json` 时 stdout 只有一份机器可读摘要。
- 无交互；退出码 0 成功、1 种子数据缺失、2 参数错误。

## 结构

- `src/keyword_research/connectors/` — 大部分 vendor 自
  [aaron-he-zhu/aaron-marketing-skills](https://github.com/aaron-he-zhu/aaron-marketing-skills)
  （Apache-2.0），溯源见 `VENDOR.md`；`_errors.py`、`wiki_search.py` 为自研。
- `src/keyword_research/pipeline/` — 六阶段流水线（seed → suggest 扩展 →
  classify → score → cluster → report，外加可选 gap 分析与机会分），自研。
  分词口径唯一出处在 `textnorm.py`（gap 与 topics 共用，防两阶段数字不可比）。
- `src/keyword_research/cli.py` — 命令行入口（console script `keyword-research`）。
- `SKILL.md` — agent 使用说明（薄封装，依赖本 CLI；软链进 `~/.trae-cn/skills/keyword-research`）。
- `RESEARCH-2026-11-29.md` — 开源/收费关键词工具补搜调研（含与 ZensInk、
  open-seo、vendor 上游的逐项对比与采纳清单）。付费侧调研沿用
  `gde-factory/scripts/keyword-research/RESEARCH-2026-09-20.md`。
