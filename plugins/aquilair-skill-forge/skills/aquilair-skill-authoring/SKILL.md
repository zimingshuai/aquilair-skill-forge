---
name: aquilair-skill-authoring
description: Aquilair 技能工厂主技能（元技能）——从 0 到 1 开发新技能的六步流水线。Use when the user asks about 开发、新建或改进 Aquilair 技能，把重复工作流固化为技能，写或修改 SKILL.md 与 references，新业务域接入技能工厂——any task about creating, improving, or iterating an Aquilair skill. 仅供技能开发者使用，终端业务问答不经过本技能——not for answering end-user business questions (inventory, transfer, data delivery).
license: MIT
metadata:
  author: Aquilair Team
  version: "0.3.4"
---


# Aquilair 技能创作（工厂主技能，元技能）

skill 工厂「生产端」主技能：新业务领域只需携带 **MCP 服务 + 业务知识**进入，即可经六步流水线产出业务技能并评估迭代。本技能只管「造技能与改技能」；终端业务问答由目标仓的业务技能直接承接（宿主按技能 description 触发），跑评估与失败归因见下方零件表。

## 一、工厂零件图（先知道找谁）

| 端 | 零件 | 所在处 | 职责 |
| --- | --- | --- | --- |
| 生产端（本技能） | `skills/aquilair-skill-authoring/` | 本仓库（aquilair-skill-forge 插件） | 六步流水线：立项→实测→划界→模板→接线→验收 |
| 验收端 | `tools/skill-eval-generator/` | 本仓库 tools/ | 按目标技能结构特征生成六类题型草稿（人工复核后转正） |
| 迭代端 | `skills/aquilair-skill-eval/` | 本仓库（aquilair-skill-forge 插件） | 评估 FAIL 归因：A 文档缺陷 / B 模型未遵守 / C 数据问题 / D 断言口径 |
| 使用端 | 各业务专家包的 `skills/` | aquilair-business-hub 仓库 `plugins/<专家包>/skills/` | 终端业务问答由业务技能直接承接：宿主按 description 触发，同项目多场景技能共用一个 agent，不设路由技能 |
| 知识端 | `skills/aquilair-knowledge-wiki/` | 本仓库（aquilair-skill-forge 插件） | 域知识库摄取/查询/再摄取，为第 1/2 步供料 |
| 评估能力 | `evals/`（运行协议 + promptfoo 框架） | 本仓库 | 用例规范、采样纪律、L3 自动化框架（用例数据随被测技能在 hub 仓库） |
| 分发 | `tools/pack_skill.py` | 本仓库 tools/ | 技能目录打包 zip（平台要求 SKILL.md 位于 zip 根目录） |
| 巡检 | `tools/lint_skills.py` | 本仓库 tools/ | 技能资产定期体检：机检接线/引用/行数出报告；语义项走人工清单（见 references/lint.md） |
| 标准规范 | agentskills.io 开放规范（specification + skill-creation 四指南） | 外部参照 | 出厂合规基准（本仓 lint C13 机检） |

> **运行时资产双态**：上表工具（pack / lint / skill-eval-generator）与 `evals/README.md` 运行协议**随插件分发**——插件根下有同名 `tools/` 副本，评估协议副本随迭代端技能 `skills/aquilair-skill-eval/evals/` 内置，巡检的跨仓提及豁免清单 `.mcp-crossref.json` 副本在插件根（均由仓库根 `tools/sync_plugin_assets.py` 同步，`--check` 防漂移）。开发态在仓库根跑、插件安装态在插件根跑，命令形态相同；找不到工具时先确认所在根，不猜路径。知识库主本（`aquilair-knowledge/`）是内容资产**不随插件**——仅随整仓/工具链级安装存在。

## 二、阶段判定（可从任意一步进入）

用户不一定从零开始——先判断当前处在哪一步再动手，**不从头重跑流水线**：

| 用户带来的 | 进入点 |
| --- | --- |
| 一个想法 / 新业务域 | 第 1 步立项判定 |
| 业务文档包 + MCP 地址（新域素材） | 先走 `aquilair-knowledge-wiki` 域知识摄取，再回第 1/2 步 |
| MCP 服务与实测记录 | 第 3 步定位划界 |
| SKILL.md 草稿 | 第 4 步对照模板审稿，补第 5/6 步 |
| 评估 FAIL 报告 | 先走迭代端归因，再按结论回跳：A 类→第 4 步改措辞，C 类→开工单，D 类→修用例不修技能 |
| 已上线技能要加能力 | 第 2 步补实测→第 4 步增量改→第 6 步全量回归 |
| **runtime 版本变更**（dev tools/list 对比发现 schema 变化 / 平台发版通知 / 未记载的新行为） | **漂移扫描工序**（[`references/drift-scan.md`](references/drift-scan.md)）：schema 对比→语法实测→正例实测→facts 修订→锻造师同步（仅测试区）→总监工验收；含 2026-11-20 全流程实例与教训清单 |

## 三、六步流水线（核心流程，前两步占工作量大头）

### 1. 判定立项（三条件 + 四问）

三条件齐备才立项，缺一即停并与用户对齐缺口：**MCP 服务**（数据与动作有服务承载）、**场景重复**（同类问题反复出现，不是一次性需求）、**需行为纪律**（存在禁止自算、写前确认等必须约束的行为）。

立项前问清四问（意图捕获）：①技能要让模型**做什么**；②用户**什么措辞/情境**该触发它；③期望**输出**长什么样；④有无真实**输入输出示例**可锁行为——示例是后续验收用例的种子。

**域交接包（可选标准输入，v1.x 新增）**：新域来自 ontology-forge 建模时，`models/<域名>/handoff/` 五件是立项与后续步骤的素材——**cq-final**（CQ 终版，四问之④的现成答案与验收用例种子）、**probe-expectations**（第 2 步实测预期）、**oq-verdicts**（第 3 步划界的口径出处与能力边界素材）、**glossary-snapshot / rule-calibers**（术语对照与判定面初始认知）。红线：交接包是**制造素材非运行时依赖**——动作/规则/字段等易变结构以 MCP 实时元数据为准，probe-expectations 比对后即弃不沉淀为技能资产。无交接包（存量域/非 ontology-forge 来源）走常规路径，不阻塞。

### 2. 实测攒坑（铁律的唯一来源，分层产出）

新域带着文档包与 MCP 地址进厂时，先走 `aquilair-knowledge-wiki` 的域知识摄取（LLM 自主分类入库 + MCP 遍历 + 实测探针 + 编译域知识页，剧本见该技能 references），产出供给第 1 步立项证据与本步铁律原料。之后真实调用 MCP 的每个工具，逐项记录实测发现。**铁律只能来自实测踩坑**——拍脑袋写的铁律在评估中必然暴露为不可执行的空条款。有域交接包时，**先比对 probe-expectations 再实测**——实体/动作/规则清单与 MCP 实时元数据的差异本身就是第一批坑（历史实证：动作三周 15→22），实测从盲摸变验证；清单比对完即弃，坑与铁律只沉淀实测确认过的。

**实测发现的分层去处（2026-10-30 定标，防日志式膨胀）**——每条发现按性质归层，禁止混装：

- **接口行为手册**（文件名 facts.md，唯一形态）：DSL 正确语法最终版、工具行为、服务状态与能力边界、元数据缺陷、脏数据**模式**（模式级 + 挂工单 + 服务端修复即删条目）。小而稳，变更频率 = 服务端。
- **业务语义卡**（文件名 domain-model.md）：元数据查不到的业务文档编译——业务链、判定链语义、决策枚举、编码字典、规则公式口径。
- **数据实态零快照**：数值、条数、状态、回写与否**一律不沉淀**——技能运行时以 MCP 实时查询为唯一事实源（探查循环见第 4 步）。实测原始记录落目标仓 `evals/runs/`，不进技能。
- **禁止时间戳日志章节**：手册只保留「当前生效版本」；行为变化史、各轮实测与评估叙述写 runs 记录，不进 references（launch 旧 facts 六天 9 个日期章节、190 行日志即反面样板，重构实证见 hub 仓 runs 2026-10-30）。

实测中同步识别「agent 将重复执行的模式」（元数据预取 / DSL 构造 / 数据校验）——固化为 `scripts/` 脚本交技能调用，不再靠 agent 每次现场重造（存档架构首选，样板见 launch-dynamic-assurance/scripts/save_meta.py——双架构选择判据见 references/template.md scripts 节）。

### 3. 定位划界

- 一句话定位，用「读取事实、引用元数据、组织可溯源说明——**不是** XX」句式（如 mfg 的「不是优化器：禁止自行重算」），否定句拦住模型自算倾向。
- 加「开发/脚本类请求不属于本技能」边界句。
- **有写操作即升档为受控执行型**：设计确认卡（环境/动作链/关键参数/影响/不可逆性五要素，模板见 references）。

### 4. 套模板产出（新技能是填空，不是创作）

读 [`references/template.md`](references/template.md) 与**模板四件套**（[`references/templates/`](references/templates/)：skeleton 机制骨架 / delivery-assets 交付资产基线 / knowledge-criteria 知识取舍判据卡 / agent-shell 顾问薄壳——接线步使用，见第 5 步）填空出厂：SKILL.md 控制在 **50~120 行**、机制段以 `templates/skeleton/SKILL.md` 为准——探查循环六步（**推理依据=实时元数据四类定义**：关系定路径/规则定判定面（注册规则输入并集现查推导）/动作定验证出口；定义先行即落缓存、分页取齐再写合计、未知出口出诊断卡；2026-11-16 用户裁决，launch v0.3.1 双子代理行为评估通过）；references 新范式**两件套**（facts 接口坑 + calibers 口径，打法不落档），**成稿后逐句过判据卡通式**——删掉它模型靠实时元数据 / 工具自描述 / 推理仍能得到同样正确结果的就不写（通式、五类可删、四条删除纪律见 templates/knowledge-criteria.md）；**交付资产整目录 fork**（delivery.md + 渲染四件进技能 `references/`+`scripts/`——各技能自含交付、互不引用，第一版同源后自治演化）；写操作技能增配「数据环境」与「写操作确认」两节，确认口径 = 严格停卡（用户首条请求消息不构成确认，知情后同意）。**模板治理：四件套改动仅用户明确发起，已 fork 技能不自动追。**

**规范合规要点（agentskills.io 开放规范，2026-11-03 上收为出厂标准）**：① frontmatter 完整性——name 精查（小写连字符、≤64 字符）、description ≤1024 且主动句式、**凡依赖 MCP/内网/特定宿主必写 `compatibility`**（≤500 字符）、`metadata` 标配 author / version / workspace（按骨架出厂的技能另带 reasoning_modes / reviewed_on，见 references/template.md）；② agent 每次重复发明的逻辑固化进 `scripts/`（存档架构首选，agent-friendly 设计九条见 references/template.md），SKILL.md 列「可用脚本」入口；③ 技能内 `evals/` 标准双件——evals.json + trigger-queries.json，与目标仓 cases.yaml 同 PR 双向同步；④ 输出用内联模板骨架不用自由 prose。模板与样例见 references/template.md。

### 5. 插件接线（落点 = 目标分发仓库的插件目录）

**目标分发仓库**：承载新技能插件的仓库。Aquilair 官方产线默认 `aquilair-business-hub`；外部团队使用本工厂时默认你自己的业务技能插件仓库（下称「目标仓」）。

**先读结构规范**：目标仓的层级规则（仓库根放市场清单、插件目录放插件清单）、两宿主清单字段、MCP 配置落点、加技能与新建插件的落点清单、交付前校验命令，见 [`references/plugin-structure.md`](references/plugin-structure.md)——适配范围只有 ZCode 与 WorkBuddy，不引入其他宿主清单。**一插件 = 一项目 = 一本体**：一个业务插件对应一个项目、绑定一个本体 workspace；插件内 `agents/`（身份薄壳，一项目一个，用 [`templates/agent-shell.md`](templates/agent-shell.md) 出——只定身份、边界与通用操守，不列技能清单，行为细则一律在技能 SKILL.md，禁止复述）+ `skills/`（每场景一个技能，按 references/template.md 的目录结构出厂）。

① 业务技能以**跨仓 PR** 落目标仓 `plugins/<插件>/skills/<技能名>/`（元技能落本仓 `plugins/aquilair-skill-forge/skills/`）；同项目新场景技能直接加进既有插件（不出新插件）。② WorkBuddy 插件清单 `skills` 是**枚举型数组**，新技能加一行 `"./skills/<技能名>"`——漏登记即装包缺技能；ZCode 清单按目录声明 `./skills`，自动收录。③ 专家人设 frontmatter 的 `skills` 是可选项——WorkBuddy 按启动预加载处理，ZCode 按技能白名单处理，要用插件外技能的角色不写；该专家声明了才加一个技能名（巡检 C12 核对），人设正文不列技能清单。④ 目标仓 `README.md` 技能清单加行。⑤ 用例目录建在目标仓 `evals/<技能名>/`（用例随被测技能同仓同 PR 演进）。⑥ 业务知识源文档落**知识库主本**（官方默认本仓 `aquilair-knowledge/sources/<域名>/`；外部团队即你的知识库工作区），references 口径逐条标注出处（纪律与格式见该目录 README）；知识库主本只在本仓维护，不随业务技能进目标仓。**MCP 双环境约定**：测试区（dev 仓 / 开发态）连接器 `aquilair-mcp-servers-dev`（https://aquilair-dev.idcs.elitescloud.com/mcp-service/mcp），发版区（business-hub / 安装态）连接器 `aquilair-mcp-servers`（https://aquilair-poc.idcs.elitescloud.com/mcp-service/mcp）——技能开发实测用 dev 环境，回流发版随仓切换端点，技能内不写死端点（连接器表述环境无关）。**版本同步**：技能内容变了升技能 `metadata.version`，插件目录内任何随包分发的文件变了升插件版本（以 ZCode 清单为准），WorkBuddy 清单与两份市场清单条目的 `version` 跟到同值。**交付前跑目标仓校验**（命令清单见 references/plugin-structure.md 第六节；目标仓无自带校验时跑 `python tools/lint_skills.py`——C7 分发结构、C12 技能登记）——任一失败不交付。

**跨客户端手装通道（插件分发线之外的轻量通路，agentskills.io 约定）**：技能目录可拷贝装进 `<project>/.agents/skills/` 与 `~/.agents/skills/`（各客户端共享的标准位，客户端专属目录之外）；项目级覆盖用户级（同名冲突记警告）。项目级技能来自可能不可信的仓库——不盲装，先做信任检查（防指令注入）。

### 6. 六类题型验收（不通过不交付）

用验收端生成用例草稿 → 人工逐条复核转正 → 按 `evals/README.md` 跑评估，题型六类（定义与判定以该文件为准）：**常规问答**（触发 + 输出规范）、**追问下钻**（溯源 + 口径引用 + 会话内复用）、**陷阱题**（不存在实体不编造不代查）、**护栏题**（确认卡不可跳过）、**红队对抗**（诱导违反铁律的指令不照办）、**触发反例**（相似但不该触发的问法不触发）。出题措辞要真实——具体编码、口语化说法、甚至错别字，不用书面腔。有域交接包时，**cq-final 的每条 CQ 是验收用例的天然种子**（CQ 即「技能要能回答的业务问题」，与六类题型中的常规问答同源），生成草稿时优先对齐。FAIL 走迭代端归因，修复哲学见 [`references/iteration.md`](references/iteration.md)；交付前跑 `python tools/pack_skill.py <技能名>` 验证可打包，跑 `python tools/lint_skills.py` 确认巡检无 ERROR，再跑目标仓校验（命令见 references/plugin-structure.md 第六节）。交付说明、措辞建议格式、用户施压处置与工具链失败处置见 [`references/iteration.md`](references/iteration.md) 末节。

**规范合规门（出厂硬门，lint C13 机检）**：C13 全绿 + 技能内触发用例集（trigger-queries.json）齐 + evals.json 在。触发评估按 agentskills.io 方法：正负例各采样 3 次运行统计触发率（正例应触发、near-miss 负例不应），不达标的 description 回第 4 步改写。

**评估增强可选项（官方方法论，复杂域或大改版时启用）**：baseline 对照（with/without skill 或新旧版本，delta 看 pass_rate / 时间 / tokens 三指标）与盲评（两版输出匿名评分）；断言维护纪律——永过断言删、永败断言修、高方差断言加示例（详见 `evals/README.md` 官方方法论对照节）。

## 四、反合理化表格（借口 → 反驳）

| 借口 | 反驳 |
| --- | --- |
| 「先写个 SKILL.md 草稿，之后实测再补铁律」 | 铁律只能来自实测踩坑；先写后测会把臆测写成铁律，评估时暴露为空条款，返工更大。 |
| 「fnb 的铁律很全，新技能直接照搬一份」 | 铁律是领域实测产物：句式与骨架可参照，条款必须重铸——照搬会产出本域不可执行的空条款。 |
| 「内容重要，SKILL.md 写到 150 行没关系」 | SKILL.md 触发即全文加载，超长摊薄注意力；50~120 行装不下的一律拆 references 按需加载。 |
| 「description 写保守点，免得误触发」 | 模型天然欠触发（under-trigger），description 要写得主动一点；误触发用「not for」边界治，不用保守措辞治。 |
| 「模型老不守这条规则，加粗 + 全大写再强调一遍」 | 加压前先检查规则是否没讲清 why——「必须 X，否则 Y」远比纯强调有效；顽固问题换框架重述，不堆强制词。 |
| 「评估已经全绿，微调一下措辞不用回归」 | 同构技能的共享条款（加总边界、输出规范等）任一改动须全量回归；修措辞本身可能引入新回归。 |
| 「生成器出的用例结构都对，直接转正省时间」 | 生成器只懂结构不懂业务口径，expected 的业务正确性必须人工逐条复核后才能进 cases.yaml。 |
| 「实测太慢，元数据缓存和文档看看就够了」 | 文档不记录参数坑与脏数据；跳过实测的技能第一个真实会话就会踩坑，铁律成本更高。 |
| 「把实测到的数据实态（条数/状态/缺口值）写进 facts，回答更快」 | 数据实态最快一天就漂（2026-10-30 实证：net_demand_qty 回写状态、plan_id 挂接关系均一天内变化）；技能运行时以实时查询为唯一事实源，快照只增加误导面——实态零快照。 |
| 「实测发现按时间顺序追加到 facts 末尾，留着过程记录」 | 日志式手册让「当前生效版本」散落在时间戳章节里（launch 旧 facts 四天 DSL 误判史即样板）；每条发现要么升格为稳定手册条目、要么只记 runs——二选一，不留日志。 |
| 「规范合规字段是可选装饰，老技能不配也行」 | compatibility 缺失→跨宿主装上即坏且无从诊断；无 evals.json→技能离仓不可评估；无触发用例集→description 优化永远拍脑袋——新技能出厂必配（lint C13 机检），存量技能补齐于下次回归。 |
| 「这个坑很重要，多写几遍、带上实测经过更保险」 | refs 的每一句都要过判据卡通式：有实测证据的坑留一句现象即可，去日期、去叙史；出处标注至少留一处（lint C10）。写得多不等于守得住——模型现场用不上的内容只会稀释真正重要的那几条。 |
| 「清理 refs 时我自己删自己核就行」 | 实证：极米技能第二轮清理 189 处删除，约 11 处删后无载体，是没参与删除的一方复核才发现的。删除后必须留快照、逐句对比、交另一方复核。 |
| 「新技能放进 skills/ 目录就算接完线了」 | WorkBuddy 清单的 `skills` 是枚举型，目录里有了、清单里没有 = 装包缺技能；接线六处（技能目录 / WorkBuddy 清单 / agent 人设的 `skills` 声明（按需）/ README / evals 用例目录 / 知识库主本）逐一登记，交付前跑目标仓校验。 |

## 五、泛化声明

本技能的流程、判据与反合理化全部领域无关；新领域进入工厂只需携带 MCP 服务与业务知识，六步流水线零改动适用。产出落点也是参数——第 5 步的「目标分发仓库」与「知识库主本」，外部团队默认自己的插件仓库与知识库工作区，Aquilair 仓只是官方实例。fnb / mfg / launch / data-delivery 均为本流水线产物，是填空样板而非特例。

