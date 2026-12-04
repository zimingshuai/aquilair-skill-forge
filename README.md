# Aquilair 业务锻造师（aquilair-skill-forge）

> 天鹰智能中枢（Aquilair）的**技能工厂插件仓库**：六步流水线产出新业务技能、评估失败自诊断、域知识库摄取编译。**产出以跨仓 PR 进入** [aquilair-business-hub 仓库](https://code.elitescloud.com/el-aquilair/business-hub)（智能应用中枢，终端业务技能的分发插件）——本仓库是产线，那边是产品。

## 产线关系（一张图）

```
新业务域（MCP 服务 + 业务知识）
        │
        ▼
┌─ 本仓库（业务锻造师）──────────────────┐
│  knowledge-wiki 摄取编译域知识库（主本）   │
│  skill-authoring 六步流水线造技能         │
│  skill-eval-generator 生成用例草稿        │
│  首次验收评估（evals 能力层，本仓跑）      │──通过──▶ 跨仓 PR 进 hub 仓库
│  skill-eval FAIL 归因（迭代）             │         （技能 + 用例，cases 随技能同 PR）
└────────────────────────────────────┘              │
                                                     ▼
                                          hub 版本递增 → 市场源刷新 → 终端用户更新
```

## 包内容

### 元技能（随 aquilair-skill-forge 插件分发，仅供技能开发者）

- 🏗️ `aquilair-skill-authoring`：工厂主技能——新业务领域携带 MCP 服务 + 业务知识，经六步流水线（立项→实测→划界→模板→接线→验收）产出业务技能并评估迭代
- 🔍 `aquilair-skill-eval`：评估失败自诊断——读评估报告与 transcripts 轨迹，按四类归因（A 文档缺陷 / B 模型未遵守 / C 数据问题 / D 断言口径）给带证据的反哺建议；评估运行协议副本随本技能 `evals/` 内置
- 📚 `aquilair-knowledge-wiki`：域知识库——喂文档 + MCP 地址自动摄取编译知识库（主本在本仓 `aquilair-knowledge/`），支撑溯源问答与再摄取迭代

### Agent 人设（随插件分发，面向技能开发者）

- ⚒️ `agents/aquilair-skill-smith.md`：业务锻造师「天工」——技能工厂总师人设，编排六步流水线、域知识供料、评估归因与工具链验收；只产草稿与报告，发布权威在开发者。跨宿主接入方式参照 [hub 仓库](https://code.elitescloud.com/el-aquilair/business-hub) README「人设与宿主接入」一节（frontmatter 字段映射通用）。

### 业务技能（不在本仓库）

终端业务技能（fnb 库存诊断 / mfg 多工厂调拨 / launch 上市保障 / xgimi 供需平衡 / data-delivery 数据交付）在 aquilair-business-hub 仓库分发；接线指引见 authoring 第五步。

## 快速开始

### 安装插件（技能开发者）

| 宿主 | 安装 |
| --- | --- |
| ZCode | 插件市场添加仓库（根目录 `marketplace.json`）→「个人 → aquilair-forge」安装 |
| WorkBuddy | `python tools/sync_plugin_assets.py && python tools/adapt_workbuddy.py`（同步运行时资产副本 + 生成两份市场清单与 WorkBuddy 插件清单、agent 扩展键）→ 插件市场添加本仓库根目录为市场源 → 安装「Aquilair 业务锻造师」（细节见 [WORKBUDDY.md](WORKBUDDY.md)） |
| 只认 Agent Skills 标准的智能体 | 拷 `plugins/aquilair-skill-forge/skills/` 下元技能目录到其技能目录（工厂工具链与评估框架需另取本仓 `tools/`、`evals/`） |

本插件不绑 MCP、无 hook（评估/摄取所需的 MCP 连接走宿主会话或各技能自带寻址）。

### 造一个新技能（六步流水线）

加载 `aquilair-skill-authoring` 技能后按其流水线执行；可从任意阶段进入（新域素材 / SKILL.md 草稿 / 评估 FAIL 报告均有对应入口）。关键纪律：

- **铁律只能来自实测踩坑**（第 2 步真实调用 MCP 记事实卡片，文档不记录参数坑）；
- **首次验收不通过不交付**（第 6 步六类题型，evals 能力层主本在本仓 `evals/`）；
- **交付 = 跨仓 PR**：技能 + 用例同一 PR 进**目标分发仓库**（官方产线默认本组织的 hub 仓库；外部团队使用本工厂时即你自己的业务技能插件仓库——第 5 步接线六处的泛化指引见 authoring SKILL.md）。

## 知识库主本

`aquilair-knowledge/` 是域知识库**主本**（sources/ 源文档溯源区 + research/ 调研与决策记录）：摄取、编译、再摄取都在本仓进行；知识库内容以本仓为唯一载体，不进业务仓。

## 评估体系（能力层）

用例规范（六类题型）、运行协议（pass^3 采样）、回归纪律（零容忍红线）与 promptfoo L3 框架的主本在本仓 [`evals/README.md`](evals/README.md)；用例数据层（cases + runs）随被测技能在 hub 仓库，改技能措辞后在 hub 仓跑全量回归。当前基线：3 技能 37/37 全部 `mature: true`。

## 开发质量门禁

- **pre-commit**：`pip install pre-commit && pre-commit install`（用例格式校验；hub 仓挂同款 vendored 副本）；
- **lint 巡检**：`python tools/lint_skills.py`（C1~C13 机检 + 仓库级一致性；C7 查插件分发结构、C12 查 WorkBuddy 技能登记（清单，及人设声明的 `skills`））；
- **基础设施测试**：`python tests/run_infra_tests.py`（发布前，断言插件结构与分发 zip 规范）；
- **打包验证**：`python tools/pack_skill.py <技能名>`（SKILL.md 位于 zip 根、知识库随包）；
- **插件资产同步自检**：`python tools/sync_plugin_assets.py --check`（插件内运行时副本与仓库根源漂移检查——源改了副本没同步即拦截）；
- **宿主适配自检**：`python tools/adapt_workbuddy.py --check`（两份市场清单、WorkBuddy 插件清单、agent 扩展键漂移检查）；
- **本机刷新链路测试**：`python tests/run_workbuddy_refresh_tests.py`（发布前；在隔离的临时用户目录里跑配置加载、缺配置拒绝与端到端装配，不碰本机 WorkBuddy）。

### 远程一致性（release-publish.json）

仓库根放一份 `release-publish.json`（`{"remotes": [...]}`，列出需要同步的全部远程名，须与 `git remote` 一致且包含分支上游远程）即启用远程一致性：推送与发版工具会自动把分支和标签同步到 `remotes` 里的全部远程，并以远程实际引用（`git ls-remote`）为准逐项校验。GitHub 落后时无需裸 push——直接重跑推送命令即可，工具识别到没有未推送提交但镜像落后时仅补推镜像（不写 CHANGELOG、不建新标签）。发版前预检会拦住这几种情况：远程之间分支或标签不一致（含 GitHub 落后）、远程与本地分叉、任一远程无法访问、本地已有标签在各远程不一致——本次正在发版的标签除外（它在远程的缺失正是发版要补的）；预检在打标签之前完成，被拒绝时不产生版本节和标签。配置文件需要提交进仓库，因为发版要求工作区干净，未提交的配置文件会让发版被拒绝。任何校验失败命令都以非零退出并在日志中逐条说明，不做静默降级。

### 发版同步飞书（release-publish.json）

在「远程一致性」的基础上把 `release-publish.json` 补成完整形态即启用发版同步飞书：`label` 仓库标识；`changelog_doc_url` / `install_doc_url` 两篇飞书文档地址（《版本与更新记录》与插件安装主文档）；`record` 更新记录明细区的组标题与条目标题前缀；`overview` 当前版本总览的表头、标题前缀、本体行标识与列号；`install` 主文档的表头、清单行标记、安装包名模板（`{version_number}` 是去 v 的版本号，如 `aquilair-ontology-forge-0.6.2.zip`）、列号、专家介绍、更新说明前缀与模板、安装步骤前缀、现行形态前缀；`artifacts` 随发版上传的工件清单（源码快照 zip、打包命令、diffstat；source_snapshot 与 diffstat 各至多一项，command 可多项——如专家包打包与独立技能 zip 打包各一条）；`notify` 通知目标（`chat` 群聊 / `user` 个人）、发送身份（`identity`：`user` 用户 / `bot` 机器人，文档读写始终走用户身份）与消息模板（`{title}`、`{notes}`、`{changelog_doc_url}` 等九个占位符）。所有键必填，占位符全局统一含义：`{version}` 是发版标签原文（如 `v0.6.1`），`{version_number}` 是去 v 的版本号（如 `0.6.1`）。`install.note_template` 中 `{notes}`（notes_plain 纯文本摘要）必含，`{version}` 可选（更新说明段不带版本号时省略），除这两个占位符外不得有其他花括号。

`install` 的安装包分两种模式（互斥，按 `packages` 有无自动识别）。**单包模式**（默认）：`package_name_template` 与 `install_step_prefix` 必填，包清单版本必须等于标签版本。**多包模式**（配置 `packages` 或 `packages_source`，两者互斥）：一仓多安装包（每包版本独立于仓标签）。`packages` 为显式清单数组 `[{"manifest": <包清单的仓库相对路径>, "package_name_template": <该包命名模板，含 {version_number}>}, …]`；`packages_source` 为目录发现模式——`{"dir": <包目录，可以是 "."（仓库根）或 "plugins" 这类仓库相对目录>, "name_template": <含 {package_name} 与 {version_number}>, "order": [<可选优先顺序>，未列者按字母序垫底], "non_package_dirs": [<可选，登记不打包的目录名>]}`，包清单固定在 `<包目录>/.codebuddy-plugin/plugin.json`（与本体仓、技能工厂仓一致）；发布时自动发现 `dir` 下每个含合法清单的子目录（以 `.` 开头的隐藏目录忽略；`non_package_dirs` 登记的目录不打包，登记了 `dir` 下不存在的目录名报错防拼错；清单缺失/缺字段/名称不符一律报错指名），**新增包只需把包目录放进 `dir` 所指目录（业务仓现为 `plugins`）并正常发版，配置零改动**；目录发现还可配 `legacy_before`（可选，结构迁移记录）——`{"tag": <分界标签 vX.Y.Z>, "dir": <旧布局包目录>, "manifest": <旧布局清单相对包目录的路径>}`，版本早于该分界标签的历史发版标签按旧布局（包在 `<dir>/<包名>/`、清单在 `<包目录>/<manifest>`）做包集合发现与版本读取，不早于分界的标签与本次发版的快照恒用现行布局，未配置时一律按现行布局（旧布局下每个子目录必须有合法清单的纪律不变）。两种多包形态下上述单包两键必须缺席，`manifest` 仅作工件存在性锚，不校验等于标签版本。多包行为：同步前从本次标签快照与上一发版标签分别读取各包清单版本（发现模式为两代目录发现，并据此判定新包/移除包），合成「组合版本」——按有效顺序分组（版本相同的包合为一组，组内短名 = 包名第一个连字符前的段，组间用全角＋连接，如 `v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）`）；总览表当前版本格写组合版本、发布日格写纯发版日期；主文档清单表版本格等于新组合则跳过、等于旧组合则重写、其他一律报错；清单表包名格与安装步骤按「逐包旧 zip 名 → 新 zip 名」三态处理（全部不含旧新名视为静态跳过、部分缺失报「文档与仓库不一致」）；发现模式另自动再生成三处枚举文本（清单表目录清单段、安装步骤括号清单、「现行形态」段包名-版本段——增包/删包/升版统一适用）；「现行形态」段更新日期；附件区逐包检查，同名卡片已存在跳过，否则以该包旧版卡片为锚插入，**新包**（上一发版标签中无此包）无旧版卡片时改以 `attachment_group_heading` 所指附件分组的最后一张卡片为锚；发现模式可配 `profile_template`（含 `{experts}` 占位，渲染为各包清单 displayName·profession 按序连接），配置后 `profile_lead`/`profile_body` 必须缺席。

发版成功且标签在全部远程一致后，`release_record.py` 会自动调用 `release_publish.py`，同步以下位置：①《版本与更新记录》明细区新增本版条目（`### 标题 + 发版要点`）；②条目之下按 `artifacts` 顺序上传工件附件；③当前版本总览表本体行的当前版本 / 发布日 / 内容摘要与总览标题日期；④主文档清单表本体行的安装包名、版本与内容介绍；⑤主文档更新说明引用块（②条目内容与「更新说明」日期）；⑥主文档安装步骤与「现行形态」段里的包名与日期；⑦主文档附件区上传新安装包；⑧按 `notify` 配置发送发版通知。

重跑是安全的：每一步先读文档现状再做判断，已做过的跳过、缺的补上；通知带幂等键（`{label}-{version}`），同键重发不会产生第二条消息。任一步失败命令以非零退出并在标准错误输出 `====飞书发布失败====: 步骤=…；原因=…`（发版本身不回滚）；修复后直接重跑 `python tools/release/release_publish.py --repo <仓库> --version <标签>`，可先加 `--dry-run` 只读预览每一步「将写入」还是「已做过将跳过」。

一键安装链接不在自动范围内：新安装包上传后需人工在 WorkBuddy 重新分享，再把新链接更新到主文档 3.2 节。

### WorkBuddy 本机刷新链路（本机配置不入库）

`tools/release/` 下另有三个脚本把三仓的专家包装配进本机 WorkBuddy：`refresh_aquilair.py`（总入口，也是三仓 `pre-push` 钩子在推 **v 发版标签**时调用的刷新脚本）、`install_aquilair_workbuddy.py`（本体锻造师与业务锻造师两个单专家包）、`install_aquilair_team.py`（hub 四个业务专家包，校验时带上 hub 仓的行为口径闸门）。三个脚本随本仓受 git 管理，发版链技能 `aquilair-release` 的 `scripts/` 即指向 `tools/release/` 的目录联接。

机器特定值一律读本机配置 `~/.workbuddy/aquilair-tools/config.ini`（样例 `tools/release/workbuddy-refresh.example.ini`）：`[local]` 节的 `workspace` 是三个源仓库所在的本地工作区根目录，`workbuddy_user_id` 是 WorkBuddy 当前用户的专家库 id（`~/.workbuddy/experts/custom/` 下的目录名）。配置文件不进任何仓库；文件缺失、无法解析或缺字段时脚本直接拒绝执行并指名原因，不用默认值兜底。安装前备份（`backup/`）与装配暂存（`.stage*/`）同样写在 `~/.workbuddy/aquilair-tools/`，不写仓库。

维护命令（在本仓运行）：`python tools/release/refresh_aquilair.py --status` 只对比版本；无参刷新一次；`--install-hooks` 重建三仓的发版门控钩子，须用 WorkBuddy 自带的 Python 运行（钩子里的解释器路径取自执行命令的解释器）。换电脑：clone 三仓 → 按样例新建本机配置 → 用 WorkBuddy 自带的 Python 跑 `--install-hooks`。

## 目录结构

```
aquilair-skill-forge/
├── marketplace.json           # ZCode 市场清单（仓库根，ZCode 原生位置；市场名 aquilair-forge）
├── .codebuddy-plugin/         # WorkBuddy 市场清单（marketplace.json，同名市场）——仓库根只放 marketplace.json，不放 plugin.json
├── LICENSE                    # MIT 许可证全文（主本；插件目录内副本随包分发）
├── plugins/aquilair-skill-forge/  # 插件本体（目录名 = 清单 name；插件清单只在这一层，每个宿主一份、版本一致）
│   ├── .zcode-plugin/         # ZCode 插件清单（plugin.json，插件版本的唯一事实源）
│   ├── .codebuddy-plugin/     # WorkBuddy 插件清单（plugin.json，专家卡字段）
│   ├── agents/                # Agent 人设（业务锻造师「天工」aquilair-skill-smith）
│   └── skills/                # 3 元技能（authoring / skill-eval / knowledge-wiki）
├── evals/                     # 评估能力层：规范主本 + promptfoo 框架（数据层在 hub 仓）
├── aquilair-knowledge/        # 知识库主本：sources/ 溯源区 + research/ 调研决策
├── tools/                     # pack_skill 打包 / lint_skills 巡检 / skill-eval-generator 用例生成
├── tools/release/             # 发布链：推送记录 / 发版 / 双远程一致 / 发版同步飞书 / 本机 WorkBuddy 刷新三脚本（配置样例 workbuddy-refresh.example.ini；同事改动回流在 hub 仓回流卡：reflow-courier / aquilair-reflow）
└── tests/                     # 插件基础设施测试 / 发布工具测试 / 本机刷新链路测试
```

技能格式符合 [Agent Skills 开放标准](https://agentskills.io)。

## 许可证

[MIT](LICENSE) © 2026 ElitesLand Aquilair
