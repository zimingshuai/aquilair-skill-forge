# SKILL.md 填空模板（第 4 步专用）

> **新范式（2026-11-19 起，目标态）**：文件资产四件套见 [`templates/`](templates/)——`skeleton/SKILL.md` 机制骨架（探查循环六步含未知出口/铁律五类子条目化/写确认五步含参数不跨卡与幂等批量/输出规范含溯源链结构化标记/`reviewed_on` 复核字段）、`delivery-assets/` 交付资产基线（**出厂时整目录 fork 进目标技能**，各技能自含交付、互不引用）、`knowledge-criteria.md` 知识取舍判据卡（逐句判断要不要写；打法→模型推理不落档 / 接口坑→facts / 口径陷阱→calibers）、`agent-shell.md` 顾问薄壳（插件 `agents/` 的身份薄壳，一项目一个；用法见下文「插件层结构」）。治理：模板改动仅用户明确发起，已 fork 技能不自动追。
> 参照样板（均在 hub 仓 `aquilair-business-hub` 的 `plugins/<专家包>/skills/` 下，跨仓引用、勿在本仓找）：**新范式样板**（规则驱动推理 + refs 两件套 + 自含交付资产）看 `plugins/launch-poc-advisor/skills/launch-dynamic-assurance/`；**骨架基线样板**（jimi-sdb v2.5.2 抽象，2026-11-26 起为 skeleton 基线——铁律子条目化、写确认参数不跨卡/幂等深化/批量分桶、溯源链结构化标记、宿主 widget 内联出图先例）看 `plugins/xgimi-supply-demand-balancer/skills/jimi-sdb/`；旧范式存量（references 四层）看 `plugins/fnb-inventory-analyst/skills/fnb-inventory-analysis/`（解释型）与 `plugins/mfg-transfer-planner/skills/mfg-transfer-allocation/`（受控执行型）——存量技能维持原结构迭代，不强制迁移；新技能一律按新范式出厂。

## 目录结构约定

```text
<skill-name>/
├── SKILL.md          # 必需：核心指令（工具、探查循环、铁律、流程），50~120 行
├── references/       # 按需加载。新范式两件套：facts.md（接口坑）+ calibers.md（业务口径）；另有 delivery.md（自有交付规范，fork 自工厂模板）
│                     # 旧范式存量（fnb/mfg）：接口行为手册 / 业务语义卡 / 场景剧本 / 交付细化 四层——存量维持，不强制迁移
├── scripts/          # save_meta 等缓存助手（有元数据服务时必配）+ render_dashboard.py 渲染四件（fork 自工厂模板，自含交付）
├── evals/            # 标准双件：evals.json + trigger-queries.json（agentskills.io 规范，见下节）
└── assets/           # 技能行为依赖的静态资源（看板模板、确认卡/报告模板、用例夹具）——目录必须存在（.gitkeep 占位），品牌类资源不放这里（归插件层 avatars/）
```

> 插件层结构（一插件 = 一项目 = 一本体）：`agents/`（身份薄壳 + 通用操守，一项目一个，模板见
> [`templates/agent-shell.md`](templates/agent-shell.md)）+ `avatars/`（品牌头像，文件名与 WorkBuddy 清单 `avatar` 字段一致）
> + `skills/`。清单位置与字段、MCP 配置落点、市场清单条目见 [`plugin-structure.md`](plugin-structure.md)。

## frontmatter 模板

```yaml
---
name: <kebab-case-技能名，必须与目录名一致——规范精查：≤64 字符、小写字母数字与连字符、无首尾/连续连字符>
description: <一句话中文定位>。Use when the user asks about <中文触发关键词枚举>——any question about <English keywords>. 数据来自 MCP 服务 <服务名>（<只读 / 含写操作，须走确认卡>）。仅限业务问答：<开发类请求不属于本技能>——not for development tasks like <典型开发请求>, even if the topic involves <业务主题>.  # ≤1024 字符（lint C13）
license: MIT  # SPDX 标识符，Aquilair 三仓统一；许可全文见仓库根 LICENSE
compatibility: <环境依赖一句话，≤500 字符>  # 凡依赖 MCP/内网/特定宿主即必写——缺了跨宿主装上即坏且无从诊断
metadata:  # 值一律字符串；author / version / workspace 标配，reasoning_modes / reviewed_on 按骨架出厂的技能才带
  author: Aquilair Team
  version: "<语义化版本>"
  workspace: "<本体项目 UUID>"
  reasoning_modes: "<react=…；plan-then-execute=…；supervisor=…——按本技能实际形态声明（静态元数据，非运行时分派器）>"
  reviewed_on: "<最近一次人工复核日期 YYYY-MM-DD——骨架或口径重大修订时更新>"
---
```

### description 写作规范（唯一触发入口，三原则）

1. **主动一点**：模型天然欠触发，触发关键词宁可多列（同义说法、口语说法都放进去），不要指望模型「猜到」该用技能。
2. **中英混合句式**：中文触发词用「Use when the user asks about …」枚举，英文关键词用「any question about …」兜底——参照 fnb / mfg 现行写法。
3. **负向边界**：误触发一律用「not for …」句式治（写在 description 尾部 + 正文定位段重复一句），不用保守措辞治。

## 章节骨架（两型对照，按需取用）

| 章 | 解释型（fnb） | 受控执行型（mfg） |
| --- | --- | --- |
| 标题 + 定位 | 一句话定位 + 否定句 + 开发边界句 | 同左 + 加总边界句 |
| 数据环境 | —（无） | **必配**：生产 vs 沙箱定义、参数位置坑（如 `sandbox` 顶层）、混用禁令 |
| 工具表 | 服务名 + 全限定工具名 + 参数 + 用途，读写标注 | 同左；写操作工具标「**写操作，必走确认卡**」 |
| 探查循环（**两型标配**） | 以 MCP 实时查询为唯一事实源（不信快照/文档记录值/记忆值）：①锁范围 → ②选路径——**推理依据=实时元数据四类定义**（关系定路径、规则定判定面=注册规则输入并集现查推导、动作定验证出口；定义先行即落缓存）→ ③取实例（大表先探规模再分页；合计/占比须分页取齐再写）→ ④核证据（四类问题）→ ⑤收口（足以回答即停 + **未知出口**：沿依赖链找区分性证据→有承载出诊断卡）→ ⑥不足迭代，报错按坑典分流禁盲目重试。**完整机制文本以 [`templates/skeleton/SKILL.md`](templates/skeleton/SKILL.md) 为准**（launch v0.3.1 首抽象，jimi-sdb v2.5.2 骨架基线重写） | 同左 |
| 专有语法 | filter 语法表（场景/规则/示例三列） | 同左（可压缩为一行示例） |
| 铁律（Gotchas） | 禁止重判、只读边界、名称展示、不存在实体三步 | 证据优先、写前确认、默认沙箱、写后回查、错误可能发生在写入之后、不扩大动作 |
| 回答前决策 | 复用/重查判据 | 并入「确认与执行流程」 |
| 确认与执行流程 | —（无） | **必配**：准备→备沙箱→出卡→等确认→串行执行回查，五步按序 |
| 确认卡模板 | —（无） | **必配**：见下节五要素 |
| 输出规范 | 中文先结论后证据、来源标注、单据号逐字核对、表格行数上限、Emoji 表 | 同左 |
| 按需加载 | 何时读哪个 references 文件，逐条列触发条件 | 同左 |

### 确认卡模板（受控执行型必配，五要素）

```markdown
## ⚙️ 操作确认

| 项目 | 内容 |
| --- | --- |
| 执行环境 | 沙箱 `{sandbox_id 或名称}`（默认） |
| 动作链 | `{action_name_1}` -> `{action_name_2}` |
| 关键参数 | `{parameter_name}={value}` |
| 影响 | {对业务对象的预期变化} |
| 不可逆性 | {沙箱可丢弃；生产为不可逆真实写入} |

💡 回复「确认」将在**沙箱环境**执行；如需写入**生产环境**，请回复「确认，在生产环境执行」。
```

用户已明确指定生产环境时，环境行与结尾提示改为生产警示（不可逆真实业务写入）。

## 输出模板骨架（数据类回答用模板不用 prose，agentskills.io 输出模板模式）

在 SKILL.md「输出规范」节内联骨架，让模型照抄结构而不是即兴发挥：

```markdown
# 结论（一段：当前状态 + 关键数字）
## 证据（表：对象｜字段｜观测值｜来源规则/记录）
## 溯源（实体.属性 / 规则 refCode 列表）
## 可视化（图/看板落点 + 落档路径）
```

## scripts/（结合 MCP 的技能标配，双架构按场景选）

凡实测发现 agent 将重复执行的模式（元数据预取 / DSL 构造 / 数据校验）即固化脚本。两种架构按运行场景二选一：

- **首选：存档架构（save_meta 模式）**——数据由模型经宿主 MCP 连接器调用 `metadata_*` 获取（天然带宿主 OAuth 授权），脚本零凭证零网络，只做校验 / 固化 / 规范化落 `.meta-cache/`。适用 = 宿主已连 MCP 的常态运行；样板 = launch-dynamic-assurance/scripts/save_meta.py。
- **兜底：直连架构（fetch_meta 模式）**——脚本自带 `--token` 参数化直连网关批量预取（`--service / --workspace / --token / --refresh`，+ 可选 `--url` 兜底）。适用 = 宿主无 MCP 会话 / CI 批量 / 首装预热；母版 = fnb v2.0.0。
- **选择判据**：常态用存档（凭证不落脚本层）；无人值守批量才直连（token 只从环境变量 `AQUILAIR_MCP_TOKEN` 或参数传入，不落盘不进日志）。

通用适配要点：

- 缓存落技能目录 `.meta-cache/`（运行时生成、入 `.gitignore`）；空清单容错占位（如算法清单空数组写占位说明，不报错）。
- **SKILL.md 必须列「可用脚本」入口节**（提及文件名与用途——lint C13 查孤儿脚本）；脚本定位为非必需缓存刷新器，缓存与实时冲突以实时为准。

## agent-friendly 脚本设计九条（agentskills.io using-scripts，scripts/ 全部脚本适用）

1. **禁交互式提示**（硬要求）：不用 `input()`/`Confirm` 等——agent 跑在非交互 shell，交互提示会挂死整轮调用。
2. **`--help` 即接口文档**：描述 + 全部 flags + 使用示例，简洁可照抄。
3. **错误消息三要素**：错在哪 / 期望什么 / 建议试什么。
4. **结构化输出**：stdout 只放数据、stderr 放诊断，调用方（模型）可分别消费。
5. **幂等可重试**：重复执行无副作用（create-if-not-exists，不重复追加）。
6. **输入约束枚举**：合法取值写死并拒绝歧义输入，不猜调用方意图。
7. **危险操作给 `--dry-run`**：先展示将做什么，确认后再实做。
8. **退出码有语义并文档化**：0 成功 / 1 失败等在 docstring 声明，供调用方分支。
9. **输出尺寸可预测**：宿主对工具输出有 10~30K 截断——超限默认输出摘要，或给 `--output` 落文件再报路径。

## evals/ 标准双件（agentskills.io 规范，随技能目录分发）

- `evals/evals.json`：标准格式 `{skill_name, evals: [{id, prompt, expected_output, files?, assertions[]}]}`；**assertions 拆解要点**——从 expected 拆 2~4 条可验证句（含/不含什么、来源约束、顺序约束），禁「回答得好」类模糊断言。
- `evals/trigger-queries.json`：正负例各 10 条（`query / should_trigger / note` 结构）；正例须含**不点名域变体**（「六类齐套搞好了没」式，检验 description pushy 句式）；负例以 **near-miss** 为主（开发任务 / 邻域技能问法 / 边界任务），不用明显无关的凑数。
- **与目标仓 `evals/<技能名>/cases.yaml` 的关系**：cases.yaml = 产线权威（回归套件入口），技能内双件 = 随技能分发的标准格式（技能离仓仍可评估）；两件**同 PR 双向同步**，任一侧改动须同步另一侧。

## references 分层标准（第 2 步产物的形态约束；2026-11-19 升级为新范式两件套）

- **接口坑手册**（facts.md）：DSL 语法、工具行为与服务端坑、能力边界现状、元数据缺陷、脏数据**模式**（模式级 + 挂工单 + 修复即删）。**禁止**数据实态快照（数值/条数清单维护）与时间戳日志章节——实测原始记录落目标仓 `evals/runs/`；实测数字可作证据引用但不维护清单。
- **口径手册**（calibers.md）：业务文档编译（判定公式/枚举语义/编码字典/时间基准/展示计算前提与硬拦截清单）——只存「字段直觉语义≠实际口径」的静默陷阱类知识；实体/属性/关系/规则清单不维护副本（实时 `metadata_list_*` 为唯一权威）。
- **打法不落档**（2026-11-16 裁决）：场景组织/步骤顺序/判定面清单等可从元数据推导的内容一律不写——写了即模板遮蔽。
- **成稿清理**（2026-11-24 裁决）：refs 成稿后逐句过判据卡通式——删掉它模型靠实时元数据 / 工具自描述 / 推理仍能得到同样正确结果的就不写；五类可删（元数据已有 / 工具自描述已有 / SKILL.md 已有 / 常识 / 元叙述）、四条删除纪律与出处标注底线见 [`templates/knowledge-criteria.md`](templates/knowledge-criteria.md)。
- **交付规范**（delivery.md）：fork 自工厂模板（[`templates/delivery-assets/`](templates/delivery-assets/)），技能自含、自治演化。
- 旧范式存量（业务语义卡 domain-model / 场景剧本 playbook）仅 fnb/mfg 维持原结构迭代，新技能不再产出；两文件退役路径参照 launch 域 2026-11 演进（独有知识并入 calibers 后删除）。

## 写作风格四条（写每一段前对照）

1. **祈使句**：直接说「读 X 再做 Y」，不写「你应该考虑读 X」。
2. **铁律配 why**：每条铁律带上根因或后果（「必须 X，否则 Y」）。发现自己在一遍遍加粗、全大写强调时，通常是规则没讲清而不是不够响——回头补解释，不加音量。
3. **例子胜过规则**：凡要求特定输出格式（表格列、确认卡、名称展示「中文名称（编码）」），放一个字面示例，让模型照抄结构而不是猜。
4. **行数预算**：SKILL.md 全文 50~120 行；超预算先问「这段是每次都需要，还是特定场景才需要」——后者拆 references，在「按需加载」节写清触发条件。
