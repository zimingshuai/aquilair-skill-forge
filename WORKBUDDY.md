# WorkBuddy 宿主适配（aquilair-skill-forge）

> 本文件记录本仓库作为 **WorkBuddy 插件**接入的适配层：改了什么、怎么装、怎么更新、怎么自检。
> 现行结构只保留两宿主清单：插件清单在 `.zcode-plugin`（ZCode，插件版本的唯一事实源）与 `.codebuddy-plugin`（WorkBuddy）；市场清单在仓库根 `marketplace.json`（ZCode）与 `.codebuddy-plugin/marketplace.json`（WorkBuddy）。

## 一、适配层做了什么（2026-11-02 方案 A 定稿：插件自包含化）

| 项 | 落点 | 作用 |
| --- | --- | --- |
| 市场清单 | `.codebuddy-plugin/marketplace.json` | 市场名 `aquilair-forge`，插件源指向 `./plugins/aquilair-skill-forge`；WorkBuddy「添加市场源」认这个目录 |
| 插件清单 | `plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json` | `skills` / `agents` 显式数组登记（新增技能后重跑适配脚本自动续入） |
| 运行时资产副本 | `plugins/aquilair-skill-forge/tools/`（pack / lint / skill-eval-generator）+ `plugins/aquilair-skill-forge/skills/aquilair-skill-eval/evals/README.md` + `plugins/aquilair-skill-forge/.mcp-crossref.json`（巡检 C9 跨仓提及豁免清单） | **插件自包含**：安装态（宿主缓存里只有插件目录）工具、评估协议与巡检豁免清单直接可用——由 `tools/sync_plugin_assets.py` 从仓库根同步，`--check` 防漂移 |
| agent 扩展键 | `plugins/aquilair-skill-forge/agents/aquilair-skill-smith.md` frontmatter | 补 `displayName` / `profession`（缺则补）；`skills` 不生成、不改写——本插件人设有意不声明（ZCode 上声明即技能白名单，总师要用插件外的开发纪律技能；语义与取舍见技能 `aquilair-skill-authoring` 的 `references/plugin-structure.md` 第二节）；`maxTurns` 为人设自带配置；通用 `name` / `description` 键原样保留，两宿主共存 |
| 适配脚本 | `tools/adapt_workbuddy.py` | 幂等生成清单与 agent 扩展键（**不再注入 SKILL.md**——早期版本的仓库根锚点机制已删除，机器绝对路径不进版本库、宿主特定内容不污染宿主无关源文件） |

**为什么插件清单不在仓库根**：仓库根只放市场清单，插件清单只放在插件目录内——宿主按固定位置查找（ZCode 读仓库根 `marketplace.json`，
WorkBuddy 读 `.codebuddy-plugin/marketplace.json`）；仓库根出现 `plugin.json` 会被巡检 C7 判为层级错位（结构规范见技能 `aquilair-skill-authoring` 的 `references/plugin-structure.md`）。

## 二、安装（本机已装）

```bash
python tools/sync_plugin_assets.py      # 1. 同步运行时资产副本进插件目录（必跑，幂等）
python tools/adapt_workbuddy.py         # 2. 生成两份市场清单与 WorkBuddy 插件清单、agent 扩展键（必跑，幂等）
# 3. WorkBuddy 插件市场 → 添加市场源 → 选本仓库根目录 → 安装「Aquilair 业务锻造师」
```

装好后得到：3 个元技能（`aquilair-skill-authoring` / `aquilair-skill-eval` / `aquilair-knowledge-wiki`）
+ agent 人设「业务锻造师·天工」（`aquilair-skill-smith`）+ 插件根 `tools/`（打包 / 巡检 / 用例生成器）
+ 迭代端技能内置 `evals/README.md`（评估运行协议）。插件不绑 MCP，评估与摄取的数据连接走宿主会话配置。

## 三、更新与自检

```bash
git pull                                  # 上游技能或工具链更新
python tools/sync_plugin_assets.py        # 重新同步运行时资产副本
python tools/adapt_workbuddy.py           # 重新对齐清单与 agent 键（版本号读 .zcode-plugin/plugin.json，两宿主清单同版本）
python tools/sync_plugin_assets.py --check  # 只校验：副本漂移退出码 1
python tools/adapt_workbuddy.py --check   # 只校验：清单漂移退出码 1
python tools/lint_skills.py               # 巡检必须仍为 0 ERROR（仓库根跑；插件根跑同样支持）
```

宿主侧的插件副本在 `%USERPROFILE%\.workbuddy\plugins\cache\aquilair-forge\aquilair-skill-forge\<版本>\`，
是安装时点的快照；脚本改动后在插件市场里更新该插件（或删掉缓存目录重装）才会生效。

**专家卡（「我的专家」）单独注册**：WorkBuddy 的专家中心只扫描 `my-experts` 本地市场
（`%USERPROFILE%\.workbuddy\plugins\marketplaces\my-experts\`）——按该市场 `marketplace.json`
的插件条目逐个读清单，再与用户 `experts\custom\<uid>\experts.json` 的 id 求交集。
注册成独立市场 `aquilair-forge` 只会让**技能**生效，**专家卡不显示**。解决办法：

```bash
python tools/register_workbuddy_expert.py          # 仓库插件 → my-experts 副本 + 市场登记 + 专家 id（幂等）
python tools/register_workbuddy_expert.py --check  # 只校验：漂移退出码 1
```

改完重启 WorkBuddy 生效。升级版本后重跑一次即可（脚本按当前清单版本更新登记条目）。

## 四、已知限制

- **CLI 的 `plugin` 子命令在桌面端运行期间不可用**：它会尝试绑定桌面端已占用的本地端口（本机为 2829），
  报 `EADDRINUSE`。插件安装/更新请走插件市场界面；命令行侧只用 `adapt_workbuddy.py` / `sync_plugin_assets.py`
  与 `lint_skills.py` 这套工厂工具链。
- **知识库主本不随插件**：`aquilair-knowledge/` 是内容资产（资产分界，见分发口径），仅随整仓/工具链级
  安装存在；插件级安装的 knowledge-wiki 只提供摄取剧本指导，主本位置须向开发者确认。换机器时知识库随仓库搬。
- **插件态工具即副本**：`plugins/aquilair-skill-forge/tools/` 是分发副本，权威源在仓库根 `tools/`——改工具先改源，
  再跑 `sync_plugin_assets.py`；发版门禁的 `--check` 会拦截「源改了副本没同步」。
