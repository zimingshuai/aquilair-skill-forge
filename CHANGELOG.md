# 推送记录（CHANGELOG）

> 维护规则：**每次 push 走 `skill-forge/tools/push_record.py`**（打 tag `push/YYYY-MM-DD.N` +
> CHANGELOG 记一节 + 推送，三合一）——裸 push 视为违规。
> 回退方式：① 回看某次推送全量内容 `git show push/日期.序号 --stat`；② 回退单个文件/目录
> `git checkout push/日期.序号 -- <路径>`；③ 整体回退用 `git revert`（生成新提交，安全）；
> 禁用 `git reset --hard` 直推远程（违反只进不退）。
> 各节倒序排列（最新在上）；版本号不可变、只进不退。

## push/2026-12-04.5（2026-12-04 14:22）｜1 commits
- `71b776c` chore(release): 发版 v0.3.5——版本节+发版 tag
> 要点：v0.3.5 版本节提交入库（2026-12-04 发版：天工人设里过时的本体专家名改为现名）

## v0.3.5（2026-12-04）｜发版 tag `v0.3.5`
天工人设里 2 处过时的本体专家名改为现名 aquilair-ontology-forge，与本体锻造师自 0.6.2 起的命名对齐；随包技能、工具链与评估协议无变化

## push/2026-12-04.4（2026-12-04 13:52）｜3 commits
- `1bb44cf` Merge branch 'fix/persona-ontology-expert-name' into main（天工人设里过时的本体专家名改为现名，业务锻造师插件升 0.3.5）
- `9ec92e3` chore(release): 业务锻造师插件升 0.3.5#0
- `4269439` fix(agents): 天工人设里过时的本体专家名改为现名#0
> 要点：业务锻造师插件 0.3.5：天工人设里 2 处过时的本体专家名 aquilair-fde 改为现名 aquilair-ontology-forge（四名字统一时漏改），两份插件清单与两份市场清单同步升号；未发版，随下次发版分发

## push/2026-12-04.3（2026-12-04 13:32）｜2 commits
- `13d59ce` Merge branch 'chore/legacy-name-cleanup' into main（清理说明举例、测试夹具与工具注释里残留的旧名，统一为现名）
- `2548803` chore(release;tools): 清理残留旧名 aquilair-fde——说明举例、测试夹具与工具注释统一为现名#0
> 要点：旧名清理：README 与发布工具注释里的过时包名举例、端到端自测与单元测试夹具里的旧行名和旧包名、头像生成脚本注释，共 12 处统一为现名 aquilair-ontology-forge；只改说明与测试，不进安装包、不升版本

## push/2026-12-04.2（2026-12-04 12:41）｜2 commits
- `77d9df4` Merge branch 'test/publish-preview-follow-current-release' into main（发布工具单元测试夹具改为现名，只读预览用例跟随真实文档当前版本——回到全绿）
- `12eb043` test(release): 发布预览用例改为预览真实文档当前版本的下一修订版——夹具旧名对不上改名后的真实文档#0
> 要点：发布工具单元测试：夹具里的旧行名与旧包名改为现名，只读预览用例改为预览真实文档当前版本的下一修订版，自 2026-12-03 发版后的存量失败清零（195 过 1 败 → 197 条全过）；只改测试，不进安装包、不升版本

## push/2026-12-04.1（2026-12-04 11:41）｜2 commits
- `c05cf40` Merge branch 'fix/refresh-first-run-order' into main（刷新时先同步业务锻造师技能运行时——首次刷新不再误报失败，补首次刷新用例）
- `6d9715d` fix(release): 刷新时先同步业务锻造师技能运行时再跑两个安装脚本——首次刷新不再误报失败；补首次刷新用例#0
> 要点：刷新链路：业务锻造师技能运行时同步提到两个安装脚本之前，换电脑或登记被摘后的首次刷新不再误报失败；刷新链路测试新增首次刷新用例（76 → 94 条断言）

## push/2026-12-03.3（2026-12-03 17:01）｜1 commits
- `b80e83e` chore(release): 发版 v0.3.4——版本节+发版 tag
> 要点：发版 v0.3.4 版本节入库

## v0.3.4（2026-12-03）｜发版 tag `v0.3.4`
两宿主插件结构规范落地并沉淀进技能（市场清单按宿主落位、插件目录统一、巡检新增分发结构与技能登记检查）；天工人设瘦身为薄壳且不再声明技能白名单；许可证统一 MIT 随包分发；评估题型统一六类、评估技能改名 aquilair-skill-eval；知识库快照同步退役；发布链收进 tools 下的 release 目录，新增同事改动回流、多包发版同步与目录发现、本机 WorkBuddy 刷新链路入库并配置化

## push/2026-12-03.2（2026-12-03 16:09）｜3 commits
- `05f2a41` Merge branch 'feat/release-workbuddy-refresh' into main（本机 WorkBuddy 刷新链路三个脚本入库并配置化——配置加载模块与本机配置样例、备份与暂存改写运行态目录、隔离环境的刷新链路测试与 README 登记）
- `a2e8712` chore(docs): README 登记本机 WorkBuddy 刷新链路、本机配置与刷新链路测试入口#0
- `a0228b7` feat(release): 本机 WorkBuddy 刷新链路三个脚本入库并配置化——新增配置加载模块与本机配置样例；机器特定值改读本机配置、备份与暂存改写运行态目录；新增隔离环境的刷新链路测试#0
> 要点：本机 WorkBuddy 刷新链路入库并配置化：三个刷新脚本收进 tools 下的 release 目录，新增配置加载模块与本机配置样例（本机配置不入库，缺失即拒绝执行）；备份与暂存改写运行态目录；新增隔离环境的刷新链路测试；README 登记配置说明与测试入口

## push/2026-12-03.1（2026-12-03 14:52）｜23 commits
- `b2c35ff` Merge branch 'feat/two-host-marketplaces' into main（两宿主插件结构规范落地——市场清单按宿主落位、插件目录统一为 aquilair-skill-forge、巡检 C7 与 C12、许可证 MIT、评估题型六类、天工人设薄壳化）
- `c36ed11` refactor(plugin): 天工人设去掉 skills 声明与挂载技能表并同步规范模板与说明#0
- `52dd9fd` refactor(tools): 适配脚本不再生成人设 skills 列表且巡检 C12 改为声明才核对#0
- `9246acf` refactor(plugin): 天工人设瘦身为薄壳——行为条款归技能，交付沟通纪律沉淀迭代手册#0
- `e77ca25` fix(docs): 更正人设 skills 的宿主语义——两宿主都读，WorkBuddy 预加载而 ZCode 作白名单#0
- `3ab0f6f` chore(skills): 评估题型口径统一为六类#0
- `a9fc7ea` chore(license): 许可证统一为 MIT——清单字段、技能与模板声明、许可证文件随包分发并沉淀结构规范#0
- `f9cc914` chore(docs): 语义巡检收尾——落点计数、人设注释、C12 与 metadata 口径对齐#0
- `e2abee8` chore(docs): 面向使用者的文本统一插件简称为 aquilair-skill-forge#0
- `3f6fd81` feat(skills): 技能文本消歧并补元技能版本号与规范解耦说明#0
- `f0844fa` feat(lint): 巡检 C12 扩展到人设 skills 列表与 agents 登记#0
- `12b92cb` feat(adapt): 适配脚本按技能目录生成人设 skills 列表并补齐人设扩展键#0
- `7e81bf8` refactor(plugin): 插件目录统一为 aquilair-skill-forge 并更新全部路径引用#0
- `88a8f6f` feat(skills): 技能沉淀插件与仓库结构规范并清理过时的接线表述#0
- `73fd06f` fix(lint): 巡检豁免清单纳入运行时资产同步表使插件安装态巡检恢复零错误#0
- `ca872b3` feat(lint): 巡检 C7 改为插件分发结构校验且 C12 按插件目录核对清单登记#0
- `03b9183` chore(docs): 人设规范表述与目录图按两宿主现状收敛#0
- `b06e165` test(infra): 市场清单断言补严——strict 须显式为 true；新增两宿主插件清单关键字段一致断言#0
- `586855e` fix(marketplace): 适配脚本事实源缺失即报错——license 与 keywords 改为直接取 ZCode 插件清单，不再设第二份常量#0
- `5614ae3` chore(docs): 文档对齐两宿主现状——安装表只留 ZCode 与 WorkBuddy、目录结构图两份市场清单、版本事实源改读 ZCode 插件清单#0
- `ae592dd` feat(tests): 市场清单校验断言落地——基础设施测试新增两份清单齐全、集合与字段一致、范围外清单拦截，用例校验仓库根标记改为根目录市场清单#0
- `b790820` feat(marketplace): 清单按宿主落位——根 ZCode 市场与 WorkBuddy 市场两份清单由适配脚本生成，插件清单以 ZCode 清单为唯一事实源#0
- `605469f` chore(docs): 修正清单层级描述——根层只放市场清单、插件清单逐宿主列出、版本事实源写明#0
> 要点：两宿主插件结构规范落地：ZCode 市场清单落仓库根、WorkBuddy 清单落 .codebuddy-plugin，插件目录统一为 plugins/aquilair-skill-forge；巡检新增 C7 分发结构与 C12 技能登记（人设 skills 声明了才核对）；许可证统一 MIT 并随包分发；评估题型统一六类；天工人设瘦身为薄壳且不声明 skills，适配脚本不再生成人设 skills；结构规范沉淀进技能 plugin-structure.md

## push/2026-12-02.3（2026-12-02 15:54）｜1 commits
- `e4df660` chore(manifest): ZCode 清单补 license / keywords / homepage（对齐 ZCode 插件规范建议字段）
> 要点：ZCode 清单补齐建议字段

## push/2026-12-02.2（2026-12-02 13:59）｜1 commits
- `17ab435` refactor(forge): 评估技能改名 aquilair-eval-diagnostics → aquilair-skill-eval 并合并插件顶层 evals/（README 副本挪入技能 evals/ 与评估双件并列，顶层目录退役，同步项同步更新）；knowledge-wiki 移除知识库溯源问答节（知识库只服务锻造，用户裁决）；command 工件放开为可多项（配套独立技能 zip 打包）
> 要点：评估技能改名 aquilair-skill-eval 并合并插件顶层 evals/；knowledge-wiki 移除溯源问答节（知识库只服务锻造）；command 工件可多项

## push/2026-12-02.1（2026-12-02 13:41）｜1 commits
- `3d2856b` chore(knowledge): 知识库快照同步退役——hub 仓不再持有 aquilair-knowledge 快照（sync_knowledge.py 退役）；知识库主本只在本仓维护、不进业务仓（skill-smith 人设与 authoring 流水线口径联动）；业务锻造师升 0.3.4（插件目录内技能文件变更）
> 要点：知识库快照同步退役（sync_knowledge 退役，主本只在本仓）；业务锻造师升 0.3.4

## push/2026-12-01.4（2026-12-01 18:01）｜1 commits
- `18bf265` feat(reflow): 回流输入改为插件市场目录 zip——同事直接压缩 my-experts\plugins\ 发回，废弃 manifest+payload 专用格式；apply 重写为插件级两步定位（目录名→清单 name 唯一命中）、四态比对、共享技能副本采纳落主本并标注、版本号字段改动单独 ⚠️ 标记、同事所装版本参考；新增 marketplace_zip 拆分模块；测试重写 52 断言（T1 真实收集待归鸿纯技能收口后恢复）
> 要点：回流输入改为插件市场目录 zip（废弃专用回流包格式）；apply 插件级定位与共享技能主本重定向；版本号改动单独标记

## push/2026-12-01.3（2026-12-01 16:32）｜1 commits
- `88a7cc4` fix(compliance): 业务锻造师专家卡对齐 WorkBuddy 官方规范——清单补 categoryId=02-Engineering 与 author.email（照本体仓惯例），displayDescription 精简至 49 字（官方 40~50）；categoryId 此前留空系当时类目表无开发工具项，现官方已有 02 类目
> 要点：业务锻造师专家卡对齐 WorkBuddy 官方规范（categoryId/author.email/displayDescription 精简）

## push/2026-12-01.2（2026-12-01 16:18）｜1 commits
- `b449680` feat(release): 发布链适配插件目录新布局——目录发现的清单位置改为 <包>/.codebuddy-plugin/plugin.json，新增 non_package_dirs（登记不打包的目录）与 legacy_before（结构迁移前旧标签的旧布局声明，发版时据此解析上一发版标签）；回流技能定位统一为 plugins/<插件>/skills，共享技能改动落在主本；回流测试指向 plugins/ 布局并加定位单测（一致性 91 + 发布同步 195 + 回流 29 断言）
> 要点：发布链适配插件目录新布局（清单位置、non_package_dirs、legacy_before 旧标签迁移声明）；回流技能定位统一为 plugins/<插件>/skills

## push/2026-12-01.1（2026-12-01 09:40）｜1 commits
- `1f9e7d8` refactor(release): 发布链 15 工具收进 tools/release/（pack_workbuddy 仓根定位 parents[2]、tests/README/双手册路径联动，断言零改动）＋回流收集脚本移交 hub 回流卡（测试 COLLECT 改指 hub 脚本 importlib 加载、T1 带 --out、新增桌面解析断言）
> 要点：发布链收进 tools/release/（结构修复：ZCode 技能 scripts 联接不再混入产线工具与嵌套技能）＋回流收集脚本移交 hub 回流卡

## push/2026-11-30.5（2026-11-30 15:38）｜1 commits
- `4c192fc` feat(reflow): 同事技能改动回流——同事端 collect_skill_changes.py（单文件纯标准库，读 installed_plugins 定位技能目录，打包 manifest+payload 发飞书，升级前收集的时序纪律）；用户端 apply_skill_changes.py（三仓按技能名定位、四态比对出报告与 diff、--adopt/--adopt-all-modified 采纳写入并给门禁建议，不碰 git）；测试真实环境全链（收集→一致报告→模拟改动→采纳→还原）26 断言
> 要点：同事技能改动回流：collect/apply 双脚本 + 测试 + 主文档分发

## push/2026-11-30.4（2026-11-30 14:39）｜1 commits
- `b87e00d` feat(release): 新包接入零手工——packages_source 目录发现模式（order 优先+未列字母序、两代集合判定新包/移除包）、B1 目录清单段与 B4 括号清单与 B5 包名段自动再生成（增删升统一）、B6 新包分组末卡兜底锚点、profile_template 人设自动渲染、A2 写后确认改条目作用域（修三期跨条目重名误报）、README 补两种多包形态；测试拆薄 runner+用例模块（156 断言）+ e2e 新包接入轮（59 断言，v0.9.0 五包全链）
> 要点：新包接入零手工：目录发现模式 + 枚举段再生成 + B6 兜底锚点 + 人设模板 + A2 条目作用域修复

## push/2026-11-30.3（2026-11-30 12:51）｜1 commits
- `4820a23` feat(release): 业务仓多包发版同步——install.packages 多包模式（与单包两键互斥）、组合版本合成（本次标签快照与上一发版标签两代推导）、B1/B4/B5/B6 多包规则与步骤7逐包校验；模块拆分 release_publish_sources（准备段）与 release_publish_docs_multi（多包规则）；T7 改指真实文档只读预览；README 补多包模式；新增 e2e（hub 多包线 + 工厂③线复验，测试消息自撤回副本自删）；88+91 断言全绿
> 要点：多包发版同步：schema/组合版本/多包规则/模块拆分/README

## push/2026-11-30.2（2026-11-30 11:06）｜1 commits
- `f489492` feat(release): 业务锻造师启用发版同步飞书——release-publish.json 升完整形态（③条线文档同步 + 通知群机器人身份），新增 tools/pack_workbuddy.py 从插件目录构建 WorkBuddy 安装包（结构与市场装配形态一致）
> 要点：业务锻造师接入发版同步飞书

## push/2026-11-30.1（2026-11-30 09:40）｜2 commits
- `dac68c5` feat(release): 发版同步飞书——release-publish.json 补全完整形态即启用：发版成功且标签双远程一致后自动联动 release_publish，从标签导出快照并按配置工件产出源码快照/从标签检出重打的 WorkBuddy 安装包（校验清单版本=标签版本）/与上一发版标签的 diffstat，同步《版本与更新记录》新条目+三附件+总览表与标题、主文档清单表/更新说明②段/安装步骤/现行形态段/附件区，按 notify.identity（user/bot）发通知，幂等键 {label}-{version} 同键不重发；每步先读现状再判断，重跑安全（已做过跳过/缺的补上），失败不吞非零退出并指明步骤与重跑命令；README 补两节；单测 49 断言 + 可重复运行 e2e 脚本
- `e4b9b33` feat(release): 远程一致性同步——仓库根 release-publish.json 声明 remotes 后，push_record/release_record 自动把分支与标签同步到全部配置远程并以 ls-remote 实际引用校验；没有未推送提交而镜像落后时仅补镜像（不写记录不建标签）；发版预检拦远程间分支不一致（领先/落后/已分叉三态标注）、远程不可达、本地已有标签不一致（本次发版标签除外）；镜像推送失败打印 git 原始报错；修版本节位于 CHANGELOG 首行时重跑发版重复建节的既有缺陷；本仓启用 origin+github 一致性配置；新增 release_config/remote_sync 与 91 条断言测试
> 要点：远程一致性 + 发版同步飞书落地（双远程自动同步、文档与通知自动发布）

## push/2026-11-26.2（2026-11-26 11:39）｜3 commits
- `3644f56` chore(release): 发版 v0.3.3——版本节+发版 tag
- `4292968` chore(release): 升版 v0.3.3——多宿主六清单版本号推进（skeleton 可视化节删除随版发布）
- `82ea56e` fix(templates): skeleton 删独立「可视化交付」节——按 jimi-sdb v2.5.2 实证形态（出图全在输出规范条目承载，效果已验证）；落档位置与通道指引并入选型条（第 5 条），通道细节归 delivery.md
> 要点：发版 v0.3.3：skeleton 可视化节删除（骨架对齐 jimi 实证形态，出图归输出规范条目）

## v0.3.3（2026-11-26）｜发版 tag `v0.3.3`
skeleton 删独立「可视化交付」节——按 jimi-sdb v2.5.2 实证形态（出图全在输出规范条目承载）；落档位置与通道指引并入选型条，通道细节归 delivery.md（用户裁决）

## push/2026-11-26.1（2026-11-26 10:07）｜3 commits
- `336f252` chore(release): 发版 v0.3.2——版本节+发版 tag
- `a8ccefe` chore(release): 升版 v0.3.2——多宿主六清单版本号推进（jimi-sdb 骨架基线重写随版发布）
- `4a64729` feat(templates): skeleton 以 jimi-sdb v2.5.2 为骨架基线重写——铁律子条目化、写确认参数不跨卡/幂等批量/分桶回查、溯源链结构化标记、reviewed_on 复核字段、可视化交付通道选型（渲染脚本/宿主 widget 内联）+ template.md 呼应（样板登记 jimi-sdb、五子键、双基线措辞）
> 要点：发版 v0.3.2：skeleton 骨架基线以 jimi-sdb v2.5.2 重写（铁律子条目化/写确认深化/溯源链结构化/reviewed_on/交付通道选型）+ template.md 呼应登记

## v0.3.2（2026-11-26）｜发版 tag `v0.3.2`
skeleton 骨架基线以 jimi-sdb v2.5.2 重写——铁律子条目化/写确认参数不跨卡与幂等批量/溯源链结构化标记/reviewed_on 复核字段/可视化交付通道选型（渲染脚本 vs 宿主 widget 内联）；template.md 呼应（样板登记 jimi-sdb、五子键、双基线措辞）

## push/2026-11-24.2（2026-11-24 18:14）｜2 commits
- `b35b4fe` chore(release): 发版 v0.3.1——版本节+发版 tag
- `af10038` chore(release): 升版 v0.3.1——多宿主六清单版本号推进（判据卡七节+渲染基线升级随版发布）
> 要点：发版 v0.3.1：判据卡七节+渲染基线升级随版发布（升版 commit + 版本节 commit），WorkBuddy 副本随刷新迁至 v0.3.1

## v0.3.1（2026-11-24）｜发版 tag `v0.3.1`
- **判据卡升级知识取舍七节**：逐句通式 / 五类可删 / 删除四纪律 / 出处标注底线（jimi-sdb 二轮清理教训沉淀）

## push/2026-11-24.1（2026-11-24 18:07）｜3 commits
- `ee3b2f0` feat(templates): delivery-assets 渲染基线升级——spec 校验+树图/瀑布图+标签防重叠+类型/示例命令
- `d008ec6` docs(authoring): 判据卡升级为知识取舍七节——逐句通式+五类可删+四条删除纪律+出处标注底线
- `1152541` docs(authoring): 吸收插件结构五裁决——接线步改版+agent-shell 薄壳模板+模板目录更新
> 要点：判据卡升级知识取舍七节（逐句通式/五类可删/删除四纪律，极米二轮清理教训沉淀）；delivery-assets 渲染基线升级（spec 校验/树图瀑布图/标签防重叠/类型示例命令）——含积压的五裁决吸收一并在推

## push/2026-11-23.1（2026-11-23 10:28）｜2 commits
- `cf3d396` feat(tools): lint C9 跨仓提及豁免机制——.mcp-crossref.json 清单+死豁免 WARN 兜底+解析失败 fail-closed
- `a26bba2` docs(authoring): AGT-4 漂移扫描工序固化——runtime 版本变更→技能同步六步例行工序
> 要点：AGT-4 漂移扫描工序固化（drift-scan.md 六步+11-20 实例锚定）；lint C9 跨仓提及豁免（.mcp-crossref.json+死豁免 WARN+fail-closed，负向双测过）

## push/2026-11-20.7（2026-11-20 16:42）｜1 commits
- `0e82412` fix(manifest): 双 marketplace 清单版本对齐 0.3.0（.claude 0.2.2 / .codebuddy 0.2.1 均落后源 0.3.0——中台阶段一 /api/matrix 首跑抓到的漂移，同类先例 business-hub marketplace 对齐）
> 要点：中台首跑抓漂移：skill-forge 双 marketplace 0.2.2/0.2.1→0.3.0 对齐

## push/2026-11-20.6（2026-11-20 13:36）｜3 commits
- `04f2372` fix(tools): release_record rev-parse 加 --verify——不存在 tag 被回显原文误判为存在（实测坑）
- `4844618` fix(tools): release_record 版本号复用校验前置到 dry-run 之前（安全校验必须预览期暴露）
- `3e12db0` feat(tools): 发布工具 release_record——版本节+v tag+推 tag 与推送记录分离（push 是 push、发布是发布）；push_record 回滚 v-tag 随推方向保持纯推送语义
> 要点：发布工具 release_record 上线（push/release 分离）；含 --verify 与复用校验前置两修复

## push/2026-11-20.5（2026-11-20 11:38）｜1 commits
- `6acc354` chore(release): 发版 v0.3.0——CHANGELOG 版本节+发版 tag
> 要点：发版 v0.3.0（业务锻造师：模板三件套+推送工具+新范式）

## v0.3.0（2026-11-20）｜发版 tag `v0.3.0`
- **工厂模板三件套（试点）**：skeleton 机制骨架（规则驱动推理/未知出口/分页取齐/编排模式字段，launch v0.3.1 抽象）/ delivery-assets 交付基线（v0.4.3 口径+渲染四件，出厂整目录 fork）/ knowledge-criteria 三类知识判据卡；治理=模板改动仅用户发起、脚本缺陷维护同步、规范口径走用户（4278e20/6033407）
- **推送即版本工具 push_record.py**：tag+CHANGELOG+push 三合一替代裸 push（含 --also 镜像/上游远程自适应，负向测试通过）
- **authoring 新范式升级**：探查循环六步（元数据四类定义推理/定义先行缓存/分页取齐/未知出口）+ refs 两件套 + 打法退役判据 + MCP 双环境约定（dev 仓 aquilair-mcp-servers-dev / 发版仓 aquilair-mcp-servers）入接线步

## push/2026-11-20.4（2026-11-20 10:54）｜1 commits
- `084645d` fix(tools): push_record 推上游远程替代硬编码 origin——适配各仓远程命名(gitlab/github/origin)；新增 --also 镜像同步参数(逗号分隔+远程名合法性校验,镜像失败不回滚主推但如实上报)；推送计划行显示目标远程(dry-run 可验证命令构造)；负向臆造远程实测拒绝+ontology 临时分支 dry-run 实测 gitlab+镜像解析正确
> 要点：push_record 上游适配修复：origin 硬编码→upstream 远程名+--also 镜像；负向/正向 dry-run 双测通过

## push/2026-11-20.3（2026-11-20 10:42）｜1 commits
- `023d8fb` docs(authoring): 接线步补 MCP 双环境约定（dev 仓 aquilair-mcp-servers-dev / 发版仓 aquilair-mcp-servers，技能内不写死端点）
> 要点：MCP 双环境约定入工厂接线规范

## push/2026-11-20.2（2026-11-20 10:31）｜1 commits
- `eb2da2f` fix(tools): push_record 相对路径 resolve——仓名显示为空修复
> 要点：修复相对路径仓名显示；验证同日序号递增（.2）

## push/2026-11-20.1（2026-11-20 10:31）｜1 commits
- `7335e9d` feat(tools): 推送即版本工具 push_record.py——tag+CHANGELOG+push 三合一替代裸 push（负向测试 2/2 通过：已同步拒绝/非 git 拒绝）
> 要点：推送记录制度首用：工具自身上线（狗粮首例），此后三仓 push 一律走本工具

