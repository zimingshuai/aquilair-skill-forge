"""hub 多包线端到端用例（目录发现形态夹具 / 发版 v0.8.0 与逐项断言 / 幂等重跑）。

主要 Input：tools/release/release_record.py 与 release_publish.py（子进程真实发版链）、
两份验收靶副本地址（args）。夹具为 hub 目录发现形态（packages_source +
attachment_group_heading + profile_template，清单含 displayName/profession）。
主要 Output：控制台打印发版完整输出与逐项断言（check 回调）；正式写入只落
自建验收靶副本。
"""

import json
from datetime import date
from pathlib import Path

from release_publish_e2e_testkit import (NOTE_HUB, REPO_ROOT, STEPS_TO_SYNC,
                                         _commit_file, _git, _run_tool, check)
import release_publish_feishu as feishu
from release_publish import plain_notes

# HUB_PACKAGES：hub 夹具四包规格（名称 / 基线版本 / 本次版本 / 挂载技能）
HUB_PACKAGES = [
    ("fnb-inventory-analyst", "1.3.0", "1.3.1", ["skill-fnb-analysis", "skill-data-delivery"]),
    ("mfg-transfer-planner", "1.3.0", "1.3.0", ["skill-mfg-transfer", "skill-data-delivery"]),
    ("launch-poc-advisor", "1.3.0", "1.3.0", ["skill-fnb-analysis"]),
    ("xgimi-supply-demand-balancer", "1.1.0", "1.1.0", ["skill-data-delivery"]),
]
# HUB_PERSONAS：夹具四包人设（displayName.zh, profession.zh）——内容格 profile_template 渲染数据源
HUB_PERSONAS = {
    "fnb-inventory-analyst": ("仓知秋", "餐饮库存诊断师"),
    "mfg-transfer-planner": ("毕调达", "多工厂调拨专员"),
    "launch-poc-advisor": ("启航", "新品上市动态保障师"),
    "xgimi-supply-demand-balancer": ("龚衡平", "供需平衡师"),
}
# EXPERTS_TEXT_V080：v0.8.0 发版时的内容格 {experts} 渲染文本（四包按 order 有效顺序）
EXPERTS_TEXT_V080 = "、".join(f"{HUB_PERSONAS[name][0]}·{HUB_PERSONAS[name][1]}"
                              for name, _, _, _ in HUB_PACKAGES)
# COMPOSITE_OLD / COMPOSITE_NEW：发版前后的组合版本（与 HUB_PACKAGES 对应，断言用）
COMPOSITE_OLD = "v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）"
COMPOSITE_NEW = "v1.3.1（fnb）＋ v1.3.0（mfg / launch）＋ v1.1.0（xgimi）"


# ===========一、hub 多包夹具===========
def _hub_config(changelog_doc: str, install_doc: str, notify_chat: str, label: str) -> dict:
    """构造 hub 多包目录发现形态的完整发布配置（e2e 专用 label 每轮带时间戳，指向验收靶副本）。

    P4 起夹具切 packages_source（目录发现）形态：包集合发布时从包目录发现，
    新包接入只需把包目录放进 plugins/，配置一字不改。dir="plugins" 表插件根目录
    （贴真实业务仓布局）；non_package_dirs 登记插件根下不打 zip 的纯 ZCode 插件
    目录（aquilair-data-delivery，对齐真实业务仓的登记项）。

    Args:
        changelog_doc: 版本记录验收靶地址。install_doc: 主文档验收靶地址。
        notify_chat: 通知群 id。label: 本次运行的 e2e 专用 label（含时间戳后缀）。
    Returns:
        配置字典。
    """
    return {
        "remotes": ["up", "mirror"], "label": label,
        "changelog_doc_url": changelog_doc, "install_doc_url": install_doc,
        "record": {"group_heading": "业务应用包记录：", "title_prefix": "业务应用包"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（",
                     "row_label": "业务应用 · 四独立专家包",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "fnb-inventory-analyst",
                    "columns": {"package": 0, "version": 1, "content": 2},
                    "profile_template": "一域一独立专家：{experts}；支持一键安装链接（见 3.1，明细见《版本与更新记录》）",
                    "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
                    "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
                    "current_state_prefix": "现行形态（",
                    "attachment_group_heading": "业务应用包：",
                    "packages_source": {"dir": "plugins",
                                        "name_template": "{package_name}-{version_number}.zip",
                                        "non_package_dirs": ["aquilair-data-delivery"],
                                        "order": [name for name, _, _, _ in HUB_PACKAGES]}},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", "tools/pack_workbuddy.py", "--out", "{out_dir}"],
                       "manifest": "plugins/fnb-inventory-analyst/.codebuddy-plugin/plugin.json"},
                      {"type": "diffstat"}],
        "notify": {"target_type": "chat", "target_id": notify_chat, "identity": "bot",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n"
                                       "源码快照、专家安装包与改动清单见《版本与更新记录》：{changelog_doc_url}\n\n"
                                       "提醒：主文档 3.1 节一键安装链接需重新分享。"},
    }


def setup_hub_fixture(repo: Path, args, today: str) -> None:
    """搭 hub 多包形态夹具仓：plugins/ 布局包目录（贴真实业务仓：插件根下每包一目录，
    另有不打 zip 的纯 ZCode 插件登记 non_package_dirs）/ 技能实体 / MCP / 知识快照 /
    真实打包脚本 / 配置 / 基线标签。

    Args:
        repo: 夹具工作仓库路径。args: 命令行参数（文档地址、通知群、hub 仓根）。
        today: 今日日期（CHANGELOG 基线节不用，发版节由 release_record 生成）。
    """
    #   1. plugins/ 下四包目录（每包一个自包含目录，清单在 .codebuddy-plugin/）与包内
    #      技能实体、MCP 配置、知识快照（清单含 displayName/profession 供内容格模板渲染）
    for index, (name, version, _, skills) in enumerate(HUB_PACKAGES):
        _commit_file(repo, f"plugins/{name}/.codebuddy-plugin/plugin.json", json.dumps({
            "name": name, "version": version, "expertType": "agent", "agentName": name,
            "avatar": "avatars/expert.jpg", "agents": [f"./agents/{name}.md"],
            "skills": [f"./skills/{skill}" for skill in skills],
            "displayName": {"en": f"Expert{index}", "zh": HUB_PERSONAS[name][0]},
            "profession": {"en": f"Profession{index}", "zh": HUB_PERSONAS[name][1]}},
            ensure_ascii=False), "chore: 包清单")
        _commit_file(repo, f"plugins/{name}/README.md", f"# {name}\n", "chore: 包 README")
        _commit_file(repo, f"plugins/{name}/agents/{name}.md", f"# {name} 人设\n", "chore: 人设")
        _commit_file(repo, f"plugins/{name}/avatars/expert.jpg", "", "chore: 头像")
        for skill in skills:  # 技能实体进各包 skills/（共享技能为各包内副本，对齐 plugins/ 布局）
            _commit_file(repo, f"plugins/{name}/skills/{skill}/SKILL.md", f"# {skill}\n", "chore: 技能")
            _commit_file(repo, f"plugins/{name}/skills/{skill}/scripts/run.py", "print('ok')\n", "chore: 技能脚本")
    #   1b. plugins/ 下不打 zip 的纯 ZCode 插件最小目录（登记 non_package_dirs；对齐真实
    #       业务仓形态：有 .zcode-plugin 清单、无 .codebuddy-plugin 专家清单）
    _commit_file(repo, "plugins/aquilair-data-delivery/.zcode-plugin/plugin.json",
                 json.dumps({"name": "aquilair-data-delivery", "version": "0.7.3",
                             "skills": "./skills"}, ensure_ascii=False), "chore: 纯 ZCode 插件清单")
    _commit_file(repo, ".mcp.json",
                 json.dumps({"mcpServers": {"aquilair-mcp-servers": {"url": "https://example.invalid/mcp"}}}),
                 "chore: MCP 配置")
    _commit_file(repo, "aquilair-knowledge/SNAPSHOT.md", "# 知识快照\n", "chore: 知识快照")
    _commit_file(repo, "aquilair-knowledge/sources/note.md", "- 条目\n", "chore: 知识源")
    #   2. 真实打包脚本（从 hub 仓读取——e2e 验证的就是发布时要跑的脚本）与配置
    hub_pack = (args.hub_repo / "tools" / "pack_workbuddy.py").read_text(encoding="utf-8")
    _commit_file(repo, "tools/pack_workbuddy.py", hub_pack, "chore: 打包脚本（hub 仓真实实现）")
    _commit_file(repo, "release-publish.json",
                 json.dumps(_hub_config(args.changelog_doc, args.install_doc, args.notify_chat,
                                        args.hub_label),
                            ensure_ascii=False), "chore: 启用发版同步飞书配置")
    #   3. 基线版本节与 v0.7.0 标签，推两远程
    _commit_file(repo, "CHANGELOG.md", "## v0.7.0（2026-01-01）｜发版 tag `v0.7.0`\n- 基线版本\n",
                 "chore(release): v0.7.0 基线")
    _git(repo, "tag", "v0.7.0")
    _git(repo, "push", "up", "master", "v0.7.0")
    _git(repo, "push", "mirror", "master", "v0.7.0")
    print(f"====hub 夹具就绪====: {repo}（v0.7.0 已推两远程，四包基线 1.3.0×3+1.1.0）")


# ===========二、hub 发版与断言===========
def run_hub_release(repo: Path, args) -> None:
    """升版 fnb 并发版 v0.8.0（真实发版链：预检→建节→打标签→推远程→飞书发布）并逐项断言。

    Args:
        repo: hub 夹具工作仓库路径。args: 命令行参数。
    """
    today = date.today().isoformat()  # 发版日期（release_record 取当天）
    fnb_manifest = json.loads((repo / "plugins/fnb-inventory-analyst/.codebuddy-plugin/plugin.json")
                              .read_text(encoding="utf-8"))
    fnb_manifest["version"] = "1.3.1"  # 本次升版的包版本
    _commit_file(repo, "plugins/fnb-inventory-analyst/.codebuddy-plugin/plugin.json",
                 json.dumps(fnb_manifest, ensure_ascii=False, indent=2), "chore: fnb 升 1.3.1")
    release_record = REPO_ROOT / "tools" / "release" / "release_record.py"  # 发版脚本路径
    code, out = _run_tool(repo, release_record, "--version", "v0.8.0", "--note", NOTE_HUB)
    print("====hub 发版命令完整输出====")
    print(out)
    check("hub 发版退出码为 0", code == 0, f"退出码={code}")
    zip_names = [f"{name}-{new_ver}.zip" for name, _, new_ver, _ in HUB_PACKAGES]
    check("hub 定位安装包日志含四包 zip", "====定位安装包====" in out
          and all(name in out for name in zip_names), out[-400:])
    check("hub 组合版本正确（新/旧）", COMPOSITE_NEW in out and COMPOSITE_OLD in out, "")
    check("hub B6 三包旧名卡片已存在跳过", all(
        f"[B6 附件区] 已做过，跳过（{name}-{'1.3.0' if 'xgimi' not in name else '1.1.0'}.zip）" in out
        for name in ("mfg-transfer-planner", "launch-poc-advisor", "xgimi-supply-demand-balancer")), out[-600:])
    check("hub B6 新包卡片插入完成", f"[B6 附件区] 写入完成（fnb-inventory-analyst-1.3.1.zip）" in out, out[-400:])
    check("hub 飞书发布完成标志", "====飞书发布完成====" in out, out[-300:])
    assert_hub_docs(args, today)


def assert_hub_docs(args, today: str) -> None:
    """对两份验收靶副本做内容断言（新条目 / 附件 / 总览表 / 主文档各处）。

    Args:
        args: 命令行参数（文档地址）。today: 发版日期。
    """
    #   1. 版本记录副本：条目、六个附件、总览表三格、标题日期
    _, _, changelog_tree = feishu.read_doc(args.changelog_doc)
    blocks = feishu.top_blocks(changelog_tree)
    entry = feishu.find_unique_prefixed(blocks, "业务应用包 v0.8.0（", expect_tag="h3")
    check("hub A1 条目标题写入", feishu.visible_text(entry).strip() == f"业务应用包 v0.8.0（{today}）", "")
    h2 = feishu.find_unique_heading(changelog_tree, "h2", "业务应用包记录：")
    section = feishu.section_range(blocks, blocks.index(h2), {"h1", "h2", "hr"})
    figures = feishu.figures_in(section)
    expected_files = {f"{args.hub_label}-v0.8.0-src.zip", f"{args.hub_label}-v0.8.0-diffstat.txt",
                      *[f"{name}-{new}.zip" for name, _, new, _ in HUB_PACKAGES]}
    check("hub A2 六个附件卡片齐全", expected_files <= figures, f"缺={sorted(expected_files - figures)}")
    table = feishu.find_unique_table(changelog_tree, "插件包")
    row = feishu.find_unique_row(table, "业务应用 · 四独立专家包")
    cells = [child for child in row if child.tag == "td"]
    check("hub A3 版本格为组合版本", feishu.visible_text(cells[1]).strip() == COMPOSITE_NEW,
          feishu.visible_text(cells[1]).strip())
    check("hub A3 发布日格为纯日期", feishu.visible_text(cells[2]).strip() == today,
          feishu.visible_text(cells[2]).strip())
    check("hub A3 摘要格为 notes_plain", feishu.visible_text(cells[4]).strip() == plain_notes(NOTE_HUB),
          feishu.visible_text(cells[4]).strip()[:80])
    h1 = feishu.find_unique_prefixed(blocks, "一、当前版本总览（", expect_tag="h1")
    check("hub A4 总览标题日期更新", feishu.visible_text(h1).strip() == f"一、当前版本总览（{today}）",
          feishu.visible_text(h1).strip())
    #   2. 主文档副本：版本格重写、包名格静态、内容格、B2/B3/B5/B6
    _, _, install_tree = feishu.read_doc(args.install_doc)
    install_cells = feishu.table_row_cells(install_tree, "安装包", "fnb-inventory-analyst")
    check("hub B1 版本格重写为组合版本", feishu.visible_text(install_cells[1]).strip() == COMPOSITE_NEW,
          feishu.visible_text(install_cells[1]).strip())
    package_text = feishu.visible_text(install_cells[0]).strip()
    check("hub B1 包名格保持目录列表（静态跳过）",
          "fnb-inventory-analyst / mfg-transfer-planner" in package_text
          and "fnb-inventory-analyst-1.3.1.zip" not in package_text, package_text[:100])
    content_text = feishu.visible_text(install_cells[2]).strip()
    #   P4 起夹具配 profile_template：内容格 = 模板按 {experts}（四包人设）渲染的整段文本
    check("hub B1 内容格重写为模板渲染文本", content_text.startswith("一域一独立专家：")
          and EXPERTS_TEXT_V080 in content_text, content_text[:120])
    note_hits = [p for p in install_tree.iter("p")
                 if feishu.visible_text(p).strip().startswith("①业务应用")]  # 引用块内 ①段
    note_text = feishu.visible_text(feishu.unique_in(note_hits, "①业务应用 段落")).strip()
    check("hub B2 ①段按模板重写", note_text == f"①业务应用——{plain_notes(NOTE_HUB)}（见 3.1）", note_text[:100])
    head_hits = [p for p in install_tree.iter("p")
                 if feishu.visible_text(p).strip().startswith("更新说明（")]  # 引用块内标题段
    note_head = feishu.unique_in(head_hits, "更新说明（ 标题段")
    check("hub B3 更新说明日期更新", f"更新说明（{today}）" in feishu.visible_text(note_head).strip(),
          feishu.visible_text(note_head).strip()[:60])
    state_hits = [p for p in install_tree.iter("p")
                  if feishu.visible_text(p).strip().startswith("现行形态（")]  # 现行形态段
    state_text = feishu.visible_text(feishu.unique_in(state_hits, "现行形态段")).strip()
    check("hub B5 现行形态段逐包替换", "fnb-inventory-analyst-1.3.1" in state_text
          and "fnb-inventory-analyst-1.3.0" not in state_text
          and "mfg-transfer-planner-1.3.0" in state_text
          and f"现行形态（{today}）" in state_text, state_text[:160])
    check("hub B6 新包附件卡片存在", feishu.figure_by_name(install_tree, "fnb-inventory-analyst-1.3.1.zip") is not None, "")


def rerun_hub_publish(repo: Path, args, version: str = "v0.8.0") -> None:
    """同一夹具重跑 release_publish：断言全部跳过、零写入、通知不重发。

    Args:
        repo: hub 夹具工作仓库路径。args: 命令行参数（文档地址）。
        version: 重跑的发版标签（默认 v0.8.0；P4 新包轮后重跑传 v0.9.0）。
    """
    release_publish = REPO_ROOT / "tools" / "release" / "release_publish.py"  # 发布脚本路径
    revisions_before = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    code, out = _run_tool(repo, release_publish, "--version", version)
    print(f"====hub 重跑 release_publish {version} 完整输出====")
    print(out)
    check(f"hub 重跑 {version} 退出码为 0", code == 0, f"退出码={code}")
    not_skipped = [name for name in STEPS_TO_SYNC
                   if not any(line.startswith(f"[{name}") and "已做过，跳过" in line
                              for line in out.splitlines())]
    check(f"hub 重跑 {version} 全部文档步骤跳过", not not_skipped, f"未跳过={not_skipped}")
    revisions_after = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    check(f"hub 重跑 {version} 零写入（两副本版本号不变）", revisions_before == revisions_after,
          f"前={revisions_before} 后={revisions_after}")
    check(f"hub 重跑 {version} 同幂等键发送（同键不产生第二条）", f"{args.hub_label}-{version}" in out, "")
