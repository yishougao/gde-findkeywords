# HANDOFF

> 上一会话（2026-12-01）交接文档。为保持最新，本文件已整体重写；旧版在 git 历史（commit 27553f8）。

## 一句话状态

方案 A 归档改造（`d262478`，202 测试）+ SearXNG 接入 score 回退链（`9d2481c`，211 测试）均已合入 main 并推送。无待办。

## 本会话完成的工作

1. **核实 bg-remover 端到端产物可用**：`output/bg-remover/`（11-30 跑的）200/200 Measured、机会分全出、信号全走 Serper，可直接用于选题。注意 HANDOFF 旧版写的 `opportunity.md` 不存在——report.py 只产四件套（candidates/clusters/competitor-signals/gap），机会分在 candidates.json 的 `opportunity` 字段，旧版是笔误。
2. **清理弱残留词（用户选定范围，commit `d9e7bd3`）**：
   - [seed.py](src/keyword_research/pipeline/seed.py) `expand_with_suggestions`：`step_title` 种子不发扩词查询（根因：站内操作指引不是搜索语言，实测 19 条 step_title 扩词全是弱词，不止那 6 条；种子保留为可追溯候选词）。
   - [gap.py](src/keyword_research/pipeline/gap.py) `analyze`：单内容词候选（< `MIN_MATCHED_TOKENS`）不标注 `content_status`——结构性永远判 gap 的裸「Download」不再进选题清单，candidates.json 仍保留。
   - 新增测试 2 条（test_seed_cleaning.py、test_gap.py），全量 **200 passed**。
   - 已用真实 candidates.json 核对：6 条残留扩词 + 裸 Download 全部被新规则拦住。
3. **commit 习惯确认**：HANDOFF.md 已入库（`27553f8`）；`docs/free-google-tools.md` 是用户自己的，**不要提交**；`output/` 不进 git。

## 已完成：输出目录覆盖 → 归档追加（commit `d262478`）

- 顶层四文件永远是最新一轮镜像（路径不变，run_summary/测试/人工阅读零改动）。
- 每轮完整四文件自动归档到 `output/<category>/history/<date>_<HHMMSS>/`（时间戳解决同日覆盖）。
- `--snapshot` 反转为默认开，新增 `--no-snapshot`；`write_report(snapshot=True)` 默认。
- gap.md 过期残留已修：归档后顶层按本轮实际产出重建，gap 未激活时删掉旧 gap.md。
- 新增/改测试 5 条（test_report.py 时间戳目录、snapshot 关闭、同秒两轮不覆盖；test_gap.py 归档含 gap.md、过期残留删除），全量 **202 passed**。

## 已完成：SearXNG 接入 score 回退链（commit `9d2481c`）

- 回退链 `serper → searxng → firecrawl`（`score._serp_source`）：`SEARXNG_URL` 配置（`serp_searxng.is_configured()`，cli 注入 run_state）就进链，排在 Firecrawl 前。
- 级联降级：Serper 额度耗尽且配了 searxng → 切 searxng 打余下的词（不熔断整轮）；searxng 实例不可达/连续 200-空 3 次 → 切 firecrawl；firecrawl 是最后一级，失败才熔断整轮（原行为不变）。
- 信号槽位 `signals["searxng"]`，下游回退链（`report._serp_signal`、`opportunity`）已同步插入中间层。
- conftest 新增 autouse 置空 `SEARXNG_URL`（防测试直连自托管实例，与 SERPER_API_KEY 同款约定）。
- 新增测试 9 条（test_serp_searxng.py：is_configured、三条级联路径、下游槽位、cli 端到端），全量 **211 passed**。

## 已知残留（不紧急）

- Serper 代理监控/自动重启在用户自己的 infra 仓库（`~/Products/claude-automation/serper-automation`），本仓库只做 80% 配额告警。

## 项目约定（速记）

- 直接在 main 上提交；改代码前先提交未提交改动；`uv run pytest -q` 全绿再提交。
- 零网络单元测试可直跑（suggest/score 全 mock）；跑真实流水线才需代理。
- 测试命令：`uv run pytest -q`。
- 输出默认 `output/`（CWD 相对），`--output-dir` 覆盖。

## suggested skills

- **gde-handoff**：本会话结束时再交接，覆盖写根目录 HANDOFF.md。
- **keyword-research**：跑新站点/新选题流水线，或查扩词质量闸、gap 判定规则时调用。
- 不需要的：写文章用写作类技能、出图用配图类技能（见 SKILL.md 分工）。
