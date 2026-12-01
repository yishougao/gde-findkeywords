# HANDOFF — gde-findkeywords 关键词研究流水线

> 上一会话交接文档。项目根目录：`/Users/mac/SkillLibrary/gde-findkeywords`
> 最后更新：2026-12-01（会话结束时状态）

## 1. 当前状态（一句话）

报告污染治理三件套已全部合入 `main`（HEAD = `35cc4d7`），测试 **198 passed**，
bg-remover 真实端到端跑通：200/200 Measured、机会分全出、垃圾词清零。
**仓库只剩 main 一个分支，无未合并 PR。**

## 2. 本会话完成的工作（细节看 git log，不在此复述）

- **① 种子治理 + 清洗闸**（`pipeline/seed.py`）：长句种子（>7 词）不发扩词查询、
  单内容词种子（如步骤标题 `Download`）不扩词、扩词结果四道清洗闸
  （`clean_suggestion`：非 ASCII / >7 词 / 负向词表 / 与种子内容词重叠 ≤0.5）
- **③ gap 覆盖集**（`pipeline/site_seeds.py` 的 `coverage_docs` + `pipeline/gap.py`
  的 `onpage` 参数）：工具页 FAQ/标题/描述算「站内已有内容」，不再误判成 gap
- **② Serper 接入**（`connectors/serper.py` 新建 + `pipeline/score.py`）：
  `SERPER_API_KEY` 非空时逐词查 Serper（信号写 `signals["serper"]`），否则回退
  Firecrawl；响应落 `_cache`（TTL 内重跑零扣额，缓存命中不入账）
- 过程中修复：xray-pool 代理（`127.0.0.1:31085`）僵死导致 Serper 全灭，
  `launchctl kickstart -k gui/$(id -u)/com.user.xray-pool` 恢复

## 3. 用户明确的工作流约定（必须遵守）

- **直接在 main 上提交**，不开分支、不开 PR（用户 2026-12-01 明确推翻了此前
  「开分支→PR→用户手动合并」的流程）
- 改代码前先提交现有未提交改动；测试全绿再提交
- **只管这个仓库**，infra / markitdown-workflow 等其他仓库归用户自己管
- 代理逐命令/进程级指定，**绝不做 shell 全局 export**
- 文档保持简洁：不写修订说明、不写「拟入选」之类的清单
- 先查代码证实想法再动手；用户问「是不是 bug」时先逐条核实再给结论
- 所有回复、文档、注释一律简体中文

## 4. 环境与坑

- **本会话没有直接的 Shell 工具**：git / pytest / 跑流水线都通过
  `Agent(subagent_type="general-purpose")` 委托执行（子代理有 Shell）
- 仓库根 `.env`（gitignore 不入库）：`KEYWORD_RESEARCH_TRUSTED_PROXY=
  http://127.0.0.1:31085`、`SERPER_API_KEY=***（值勿写入任何文档/提交）
- **代理僵死无自动探测**：跑分全灭（全是 transient）时先
  `curl -x http://127.0.0.1:31085 https://www.google.com/generate_204` 验代理，
  不通就 kickstart（见 §2）
- 付费额度纪律：测试里 `tests/conftest.py` 的 autouse fixture 强制把
  `SERPER_API_KEY` 置空，任何测试都不得烧真额度
- 未跟踪文件（不要误提交）：`docs/free-google-tools.md`（用户自己的）、
  `output/` 下的站点跑批产物

## 5. 已知残留（不紧急，按需处理）

- `download jpeg viewer` 等 6 条弱残留扩词（父种子 `Download the JPEG` 多词过闸，
  与业务沾边，用户未要求处理）
- 代理 31085 僵死问题只做了手动恢复，没有监控/自动重启（infra 仓库归用户管）
- SearXNG 连接器已建但仍未接入 score（Serper 额度用完后的免费替代，见
  `docs/serper-dataforseo.md` §2）

## 6. 关键参考（细节都在这里，不重复）

- 项目自述与用法：`SKILL.md`（含扩词质量闸诊断口诀、gap covered 语义）
- 数据源选型与额度：`docs/serper-dataforseo.md`
- 最近端到端产物：`output/bg-remover/`（candidates.json、gap.md、
  competitor-signals.md、opportunity.md）
- 测试：`uv run pytest -q`（198 条，零真实网络，mock 到 connector 层）

## 7. Suggested skills

下个会话建议按需调用 Skill 工具：

- **keyword-research** — 本项目自带的技能，跑/理解整条流水线与报告语义前先加载
- **handoff-my** — 会话结束需要再交接时使用
