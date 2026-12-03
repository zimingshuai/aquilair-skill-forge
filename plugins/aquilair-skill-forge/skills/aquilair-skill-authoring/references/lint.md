# 技能资产巡检（lint）使用说明

> 本文件由 `aquilair-skill-authoring` 零件表「巡检」端引出：机检怎么跑、查什么；语义项为什么机检不了、人工清单怎么走。设计参照 Karpathy LLM Wiki 的 lint 工作流（调研背景见仓库 `aquilair-knowledge/research/2026-09-28-llm-wiki-karpathy.md`）。

## 一、何时跑

- **交付前**：新技能/改技能完成时（authoring 第 6 步验收已含 `python tools/lint_skills.py`，无 ERROR 才交付）
- **大改后**：共享措辞（加总边界、输出规范、确认卡条款）任一改动后的全量回归时
- **事件驱动**（优先于日历驱动）：某域 `log.md` 摄取/归档条目累计新增 N 条（`grep -c "^## \[" log.md` 可数）或 MCP 服务版本升级时，触发该域的语义巡检——不是「每月想起来跑」，是变更事件推着跑
- **定期兜底**：每月一次（服务端字段/口径变更会引发「过时」类问题）

## 二、机检（tools/lint_skills.py）

零依赖、仓库根直接跑，存在 ERROR 时退出码非零（可挂 pre-commit，与 evals/promptfoo 的本地门禁路线衔接）：

```
python tools/lint_skills.py
```

| 检查项 | 内容 | 级别 |
| --- | --- | --- |
| C1 | frontmatter name 与目录名一致 | ERROR |
| C2 | description 含「Use when」触发句式与边界句（not for / 不属于） | WARN |
| C3 | SKILL.md 行数 50~120 | 超限 ERROR / 过短 WARN |
| C4 | SKILL.md 提及的 `references/*.md` 在本技能 references/ 下存在（跨技能引用不写该路径字样，写「<技能名> 技能的 xxx.md」） | ERROR |
| C5 | references/ 无孤儿文件（未被 SKILL.md 提及） | WARN |
| C6 | 技能已进 README 技能清单 | ERROR |
| C7 | 插件分发结构（仓库根两宿主市场清单在位且可解析、仓库根不放插件清单、无 `.claude-plugin/` 与 `.codex-plugin/`、每个插件有 ZCode 插件清单、两宿主插件清单 `name`/`version` 同值、市场条目 `source` 指向插件目录且 `name`/`version` 与插件清单一致；规格见 [`plugin-structure.md`](plugin-structure.md)） | ERROR |
| C8 | 业务技能有 evals/ 用例目录 | ERROR |
| C9 | MCP 服务双向一致（无未登记服务、无死服务）；跨仓描述性提及经仓库根 `.mcp-crossref.json` 豁免——该清单副本须在插件根（随插件同步），安装态巡检才生效 | 未登记 ERROR / 死服务 WARN |
| C10 | 业务技能 references 含出处标注 | WARN（渐进达标） |
| C11 | 域知识库健康（每域 glossary/index/log 三件齐 + 编译层含出处标注——无来源页面即发现） | WARN（渐进达标） |
| C12 | WorkBuddy 技能登记完整性：每个插件的 WorkBuddy 插件清单 `skills` 数组与该插件 `skills/` 目录双向一致；清单 `agents` 登记的人设若声明了 frontmatter `skills` 列表，须与技能目录双向一致（未声明不报错——写不写由人设作者按角色定）；清单 `agents` 数组与 `agents/` 目录下带 frontmatter 的人设文件双向一致（README 等说明文档不算人设）——枚举型登记漏一项即装包缺技能或专家卡不出；ZCode 清单按目录声明无需登记 | ERROR |
| C13 | 规范合规（agentskills.io）：name 精查（≤64/小写/无首尾与连续连字符）、description ≤1024、compatibility ≤500 且为字符串、metadata 为 string→string 映射 | 前述违例 ERROR |
| C13 | 技能内 evals 双件（evals.json + trigger-queries.json）齐、scripts/ 脚本有「可用脚本」入口与文件名提及（无孤儿脚本） | WARN（新建必配，存量渐进补齐） |

C7/C12 是仓库级检查，对整个仓库执行一次（业务技能与元技能所在插件一并查）；逐技能检查里元技能豁免 C8/C10（不进评估用例目录、无业务口径）；C13 对元技能同样生效（2026-11-03 上收 agentskills.io 规范为出厂标准）。

## 三、人工巡检清单（语义项，机检不可替代）

LLM 读全部技能资产后逐项判定，**只出报告与修复建议，改动须人确认后执行**（对齐 llm-wiki「建议不自动改」纪律）：

| # | 检查项 | Aquilair 映射 | 怎么查 |
| --- | --- | --- | --- |
| 1 | 页面间矛盾 | 跨技能共享条款不一致（加总边界、输出规范措辞漂移） | 并排比对各 SKILL.md 同主题条款；`grep` 同款措辞的变体 |
| 2 | 过时论断 | MCP 服务变更后 references 的参数说明、KPI 口径、`.meta-cache` 过期 | 对照最新 `get_meta_*` 元数据复核已标注出处的口径条目 |
| 3 | 孤儿内容 | references 文件内的死段落（整节内容已无入口场景） | 通读判断；文件级孤儿机检 C5 已覆盖 |
| 4 | 被提及但无实体 | SKILL.md 承诺的章节/流程对方技能没有 | 按引用逐一跳转验证；文件级机检 C4 已覆盖 |
| 5 | 缺失交叉引用 | 接线落点齐不齐（清单见 [`plugin-structure.md`](plugin-structure.md) 第五节）+ 源文档是否落位 `aquilair-knowledge/sources/` | C6/C8/C12 机检覆盖 README、用例目录与 WorkBuddy 技能登记（清单与声明了 `skills` 的人设）；agent 人设正文是否复述技能行为或罗列技能清单、源文档落位人工抽查 |
| 6 | 术语不一致 | 同一概念跨技能叫法不同（确认卡五要素、风险等级、口径名） | 以 `aquilair-knowledge/sources/` 源文档与业务方最新说法为权威，统一改法后全量回归 |
| 7 | 知识分层违例 | references 里混入数据实态快照（数值/条数/状态/回写与否）或时间戳日志章节（「## N 轮实测」「## 2026-10-xx」式追加） | 按 authoring 第 2 步分层标准判定：实态删（运行时实时查）、行为坑升格稳定条目、日志叙述迁 `evals/runs/`；重构后抽护栏回归（迭代哲学第 7 条）。同时按判据卡通式做减法：实时元数据 / 工具自描述 / SKILL.md 已有、常识、元叙述五类可删（出处标注至少留一处，C10 机检） |

第 2 项依赖出处标注溯源链（`aquilair-knowledge/sources/README.md` 三纪律）：新源文档进来时，凡标注引用旧源的条目都要复核——没有标注就没有「过时」判定依据。

**audit 模式（推荐每季度一次）**：语义巡检用**无先验的干净会话**执行——不带构建过程记忆，只给它知识库与技能资产，对照 raw 源逐项找矛盾。构建者有作者盲区，LLM 审 LLM 的干净视角能发现「我们都习惯了」的漂移。

## 四、问题处置

- **ERROR**：修复后重跑至零，才可交付/合入
- **WARN**：不阻断，按需整改；同类 WARN 连续两轮巡检未处理则升级为交付阻断项
- 修复一律走正常 git 提交，不提供 lint 自动改写（`--fix` 类能力不做——自动改写共享条款曾造成回归事故，纪律见主技能反合理化表格）
