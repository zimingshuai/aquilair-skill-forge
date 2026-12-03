# 插件与仓库结构规范（第 5 步接线专用）

> 适用对象：技能工厂本仓与每个目标分发仓库的插件结构。宿主只适配 **ZCode** 与 **WorkBuddy**；`.claude-plugin/`、`.codex-plugin/` 等其他宿主的清单目录一律不得引入（仓库根与插件目录内都不许）。

## 一、层级规则：仓库根放市场清单，插件目录放插件清单

```text
<仓库根>/
├── marketplace.json                  # ZCode 市场清单
├── LICENSE                           # MIT 许可证全文（主本）
├── .codebuddy-plugin/
│   └── marketplace.json              # WorkBuddy 市场清单
├── .mcp.json                         # MCP 配置主本（需要 MCP 的仓库才有）
├── tools/  tests/  evals/            # 仓库级维护工具与评估用例——不进安装包
└── plugins/
    └── <插件目录>/
        ├── .zcode-plugin/plugin.json      # ZCode 插件清单（版本事实源）
        ├── .codebuddy-plugin/plugin.json  # WorkBuddy 插件清单（进 WorkBuddy 市场的插件才有）
        ├── LICENSE                        # 许可证副本（与仓库根逐字节一致，随包分发）
        ├── .mcp.json                      # MCP 配置（需要 MCP 的插件才有，随包分发）
        ├── agents/<agent名>.md            # 人设薄壳，一项目一个
        ├── avatars/<头像文件>             # 专家包头像（文件名与 WorkBuddy 清单 avatar 字段一致）
        ├── skills/<技能名>/                # 技能目录：SKILL.md + references/ + scripts/ + evals/ + assets/
        └── README.md
```

| 规则 | 为什么 |
| --- | --- |
| 仓库根**不放** `plugin.json`；`plugins/<插件>/` 的上一层只有市场清单 | 宿主按固定位置查找：ZCode 读仓库根 `marketplace.json`（不读 `.zcode-plugin/marketplace.json`），WorkBuddy 读 `.codebuddy-plugin/marketplace.json`；插件清单位于各插件目录内，放错层宿主刷新市场即找不到插件 |
| 每个宿主一份插件清单，都放在插件目录下 | 两宿主字段体系不同、各读各的；`name`、`version` 两份必须同值 |
| 不出现 `.claude-plugin/`、`.codex-plugin/` | 适配范围只有 ZCode 与 WorkBuddy，多一份范围外清单就多一处漂移面 |
| 宿主只安装 `plugins/<插件>/` 目录内的内容 | 仓库根的 `tools/`、`evals/`、`tests/` 不随插件分发——技能运行时要用的工具必须在插件目录内有一份 |
| 新建插件目录名 = 清单 `name` | 市场条目 `source`、WorkBuddy 安装包根目录名、回流定位都按它对齐 |

## 二、插件清单字段

| 字段 | ZCode `.zcode-plugin/plugin.json` | WorkBuddy `.codebuddy-plugin/plugin.json` |
| --- | --- | --- |
| `name`、`version` | 必填；`version` 是插件版本的**唯一事实源** | 必填，与 ZCode 清单同值 |
| `description`、`author{name,email}`、`homepage`、`license`、`keywords` | 必填 | 必填；文案可按宿主各写（本仓由适配脚本从 ZCode 清单生成，上两行各字段全同值；hub 专家包写英文专家文案） |
| `skills` | `"./skills"`——目录声明，新增技能自动收录 | 显式数组 `["./skills/<技能名>", …]`——枚举型，漏登记即装包缺技能 |
| `mcpServers` | `"./.mcp.json"`（需要 MCP 时） | 不声明；插件根 `.mcp.json` 随包生效 |
| `agents` | 不声明；`agents/` 目录随插件加载 | 显式数组 `["./agents/<agent名>.md"]` |
| 专家卡字段 | 无 | 专家包必带：`expertType`、`agentName`、`displayName`、`profession`、`displayDescription`、`avatar`、`categoryId`、`defaultInitPrompt`、`plugin`、`tags`、`quickPrompts`——样板看 hub 仓任一专家包清单 |

`license` 一律写 SPDX 标识符 `MIT`（Aquilair 三仓统一，不写说明文字），技能 SKILL.md frontmatter 的 `license` 同写 `MIT`。仓库根 `LICENSE` 是许可全文主本；MIT 要求分发的副本携带版权与许可声明，而宿主只安装插件目录——所以每个插件目录放一份逐字节一致的 `LICENSE` 副本随包走：有同步脚本的仓库登记进同步表（`tools/sync_plugin_assets.py`），没有的由分发门禁断言比对。

agent 人设 `agents/<agent名>.md` 的 frontmatter：通用键 `name`、`description`（触发依据）；WorkBuddy 扩展键 `displayName`、`profession`、`maxTurns`，以及可选的 `skills: [技能名列表]`。`skills` 两宿主都读，语义不同——WorkBuddy 按**启动时预加载**处理，ZCode 按子智能体的**技能白名单**处理（声明了就只见、只能加载这几个技能，不声明则继承全部）。**写不写按角色定**：要用插件外技能的角色不声明，否则在 ZCode 上加载不了白名单外的技能；只服务本域的业务专家声明本插件技能——WorkBuddy 开局即带业务技能全文，ZCode 上只见本域技能。声明了的由巡检 C12 核对与技能目录一致（未声明不报错）；适配脚本不生成、不改写这个键。**人设与技能解耦**：人设正文只写身份、边界与技能不承载的通用操守——不复述技能里的铁律、流程与输出规范（重复即多一处漂移面），也不列技能清单（宿主把可用技能目录连同触发描述发给智能体，再写一份只是第二处漂移面）；字段映射见 hub 仓 README「人设与宿主接入」一节。

## 三、市场清单与条目

| | ZCode `marketplace.json` | WorkBuddy `.codebuddy-plugin/marketplace.json` |
| --- | --- | --- |
| 顶层 | `name`、`description`、`plugins`，另带 `version: 1`、`description_i18n`、`owner{name,email,url}` | `name`、`description`、`owner{name,email}`、`plugins` |
| 条目 | `name`、`source`、`displayName`、`displayName_i18n`、`description`、`description_i18n`、`version`、`author`、`homepage`、`repository`、`license`、`keywords`、`category`、`tags` | 同左，末尾加 `strict: true` |

- `source` 写仓库内相对路径 `"./plugins/<插件目录>"`；`name`、`version` 必须等于该插件 ZCode 清单的值。
- 只进 ZCode 市场的插件（如 hub 的 `aquilair-reflow`）不出现在 WorkBuddy 市场清单里。

## 四、MCP 配置

- 需要 MCP 的插件：配置放**插件根** `.mcp.json`（`{"mcpServers": {"<服务名>": {...}}}`），随包分发；ZCode 插件清单声明 `"mcpServers": "./.mcp.json"`。
- 同一仓库多个插件共用一份配置时：仓库根 `.mcp.json` 为主本，由同步脚本（`tools/sync_plugin_assets.py` 的同步表）分发到各插件目录——**只改主本**，直接改副本会被下次同步覆盖。
- 技能内不写死端点；连接器的测试区 / 发版区双环境约定见本技能 SKILL.md 第 5 步。

## 五、接线落点清单

**加技能（落进既有插件）六处，逐一登记（第 3 处按需）**：

| # | 落点 | 说明 |
| --- | --- | --- |
| 1 | 技能目录 `plugins/<插件>/skills/<技能名>/` | 目录名 = frontmatter `name`；SKILL.md 50~120 行，references/ 与 evals 双件齐备 |
| 2 | WorkBuddy 插件清单 `skills` 数组 | 加一项 `"./skills/<技能名>"`——枚举型，漏登记即装包缺技能（ZCode 清单按目录声明 `./skills`，自动收录） |
| 3 | 插件 agent 人设 `agents/<agent名>.md`（按需） | 该专家 frontmatter 声明了 `skills` 才加一个技能名（巡检 C12 核对与技能目录一致）；正文不列技能清单 |
| 4 | 目标仓 `README.md` 技能清单 | 加行 |
| 5 | 目标仓 `evals/<技能名>/cases.yaml` | 用例随被测技能同仓同 PR |
| 6 | 知识库主本源文档 | 官方默认本仓 `aquilair-knowledge/sources/<域名>/`；外部团队即其知识库工作区 |

**新建插件**：先立骨架再走上面六处——插件目录（目录名 = 清单 `name`）、两份插件清单、`LICENSE` 副本（从仓库根拷贝，登记进同步表或分发门禁）、`agents/<agent名>.md`（用 `templates/agent-shell.md` 出薄壳）、`avatars/` 头像、`.mcp.json`（需要 MCP 时）、两份市场清单各加一条目。

**版本同步**：技能内容变了升技能 `metadata.version`；插件目录内任何随包分发的文件变了升插件版本（ZCode 清单为准），WorkBuddy 清单与两份市场清单条目的 `version` 跟到同值；版本只升不降。

## 六、交付前校验（在目标仓跑，任一失败不交付）

| 目标仓 | 命令 |
| --- | --- |
| `aquilair-business-hub` | `python tools/lint_skills.py`（末节自动带清单一致、资产同步与口径巡检）、`python tools/validate_cases.py`、`python tests/run_infra_tests.py` |
| `aquilair-skill-forge`（本仓） | `python tools/sync_plugin_assets.py` → `python tools/sync_plugin_assets.py --check`、`python tools/adapt_workbuddy.py --check`（改了 ZCode 插件清单先去掉 `--check` 重新生成）、`python tools/lint_skills.py`、`python tests/run_infra_tests.py` |
| `aquilair-ontology-forge` | `python plugins/aquilair-ontology-forge/scripts/check_dist.py` |
| 其他目标仓 | `python tools/lint_skills.py`——C7 查分发结构、C12 查 WorkBuddy 技能登记（清单与人设） |
