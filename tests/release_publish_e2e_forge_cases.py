"""技能工厂③线（业务锻造师单包）端到端用例：夹具 / 发版 v0.3.4 / 全链断言。

主要 Input：tools/release/release_record.py（子进程真实发版链）、两份验收靶副本地址（args）。
夹具为工厂仓单包完整形态（真实打包脚本随标签验证）。
主要 Output：控制台打印发版完整输出与逐项断言（check 回调）；正式写入只落
自建验收靶副本。
"""

import json
from pathlib import Path

from release_publish_e2e_testkit import NOTE_FORGE, REPO_ROOT, _commit_file, _git, _run_tool, check
import release_publish_feishu as feishu


# ===========一、技能工厂③线夹具===========
def _forge_config(changelog_doc: str, install_doc: str, notify_chat: str, label: str) -> dict:
    """构造技能工厂③线（业务锻造师）单包完整形态配置（e2e 专用 label 每轮带时间戳）。

    Args:
        changelog_doc: 版本记录验收靶地址。install_doc: 主文档验收靶地址。
        notify_chat: 通知群 id。label: 本次运行的 e2e 专用 label（含时间戳后缀）。
    Returns:
        配置字典。
    """
    return {
        "remotes": ["up", "mirror"], "label": label,
        "changelog_doc_url": changelog_doc, "install_doc_url": install_doc,
        "record": {"group_heading": "业务锻造师记录：", "title_prefix": "业务锻造师"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（",
                     "row_label": "业务锻造师（aquilair-skill-forge）",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "aquilair-skill-forge-",
                    "package_name_template": "aquilair-skill-forge-{version_number}.zip",
                    "columns": {"package": 0, "version": 1, "content": 2},
                    "profile_lead": "业务锻造师",
                    "profile_body": "：技能工厂元技能（创作 / 评估自诊断 / 域知识库）+ 专家卡「天鹰·业务锻造师」"
                                    "+ 插件自带工具链与评估协议；支持一键安装链接（见 3.3，明细见《版本与更新记录》）",
                    "note_heading_prefix": "更新说明（", "note_prefix": "③业务锻造师",
                    "note_template": "<p><b>③业务锻造师 {version}</b>——{notes}（明细见《版本与更新记录》）</p>",
                    "install_step_prefix": "解压 aquilair-skill-forge-", "current_state_prefix": "现行形态（"},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", "tools/release/pack_workbuddy.py", "--out", "{out_dir}"],
                       "manifest": "plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json"},
                      {"type": "diffstat"}],
        "notify": {"target_type": "chat", "target_id": notify_chat, "identity": "bot",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n"
                                       "源码快照、安装包与改动清单见《版本与更新记录》：{changelog_doc_url}\n\n"
                                       "提醒：主文档 3.3 节一键安装链接需重新分享。"},
    }


def setup_forge_fixture(repo: Path, args) -> None:
    """搭技能工厂③线夹具仓：插件形态 + 标签内真实打包脚本 + 配置 + v0.3.3 基线标签。

    Args:
        repo: 夹具工作仓库路径。args: 命令行参数。
    """
    _commit_file(repo, "plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json",
                 json.dumps({"name": "aquilair-skill-forge", "version": "0.3.3"}), "chore: 插件清单")
    _commit_file(repo, "plugins/aquilair-skill-forge/agents/forge.md", "# 业务锻造师\n", "chore: 人设")
    _commit_file(repo, "plugins/aquilair-skill-forge/avatars/expert.jpg", "", "chore: 头像")
    for skill in ("skill-create", "skill-eval"):
        _commit_file(repo, f"plugins/aquilair-skill-forge/skills/{skill}/SKILL.md", f"# {skill}\n", "chore: 技能")
    _commit_file(repo, "plugins/aquilair-skill-forge/tools/pack.py", "print('ok')\n", "chore: 插件工具")
    forge_pack = (REPO_ROOT / "tools" / "release" / "pack_workbuddy.py").read_text(encoding="utf-8")
    _commit_file(repo, "tools/release/pack_workbuddy.py", forge_pack, "chore: 打包脚本（工厂仓真实实现）")
    _commit_file(repo, "release-publish.json",
                 json.dumps(_forge_config(args.changelog_doc, args.install_doc, args.notify_chat,
                                          args.forge_label),
                            ensure_ascii=False), "chore: 启用发版同步飞书配置")
    _commit_file(repo, "CHANGELOG.md", "## v0.3.3（2026-01-01）｜发版 tag `v0.3.3`\n- 基线版本\n",
                 "chore(release): v0.3.3 基线")
    _git(repo, "tag", "v0.3.3")
    _git(repo, "push", "up", "master", "v0.3.3")
    _git(repo, "push", "mirror", "master", "v0.3.3")
    print(f"====工厂夹具就绪====: {repo}（v0.3.3 已推两远程）")


# ===========二、工厂发版与断言===========
def run_forge_release(repo: Path, args) -> None:
    """升版并发 v0.3.4，断言业务锻造师③线全链在副本上走通（含标签内打包脚本）。

    Args:
        repo: 工厂夹具工作仓库路径。args: 命令行参数。
    """
    manifest_path = "plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json"  # 清单相对路径
    manifest = json.loads((repo / manifest_path).read_text(encoding="utf-8"))
    manifest["version"] = "0.3.4"  # 本次发版版本（与标签一致，单包校验要求）
    _commit_file(repo, manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2),
                 "chore: 升版 0.3.4")
    release_record = REPO_ROOT / "tools" / "release" / "release_record.py"  # 发版脚本路径
    code, out = _run_tool(repo, release_record, "--version", "v0.3.4", "--note", NOTE_FORGE)
    print("====工厂发版命令完整输出====")
    print(out)
    check("工厂发版退出码为 0", code == 0, f"退出码={code}")
    check("工厂定位安装包日志", "====定位安装包====" in out and "aquilair-skill-forge-0.3.4.zip" in out, out[-400:])
    check("工厂 B1 版本格替换（v0.3.3→v0.3.4）", "替换前: v0.3.3" in out and "替换后: v0.3.4" in out, "")
    check("工厂 B4 安装步骤包名替换", "[B4 安装步骤] 完成" in out, out[-400:])
    check("工厂 B6 新包卡片插入", "[B6 附件区] 完成" in out, out[-400:])
    check("工厂 A4 总览标题同日跳过", "[A4 总览标题] 已做过，跳过" in out, out[-300:])
    check("工厂飞书发布完成标志", "====飞书发布完成====" in out, out[-300:])
    _, _, install_tree = feishu.read_doc(args.install_doc)
    check("工厂 B6 副本含新卡片", feishu.figure_by_name(install_tree, "aquilair-skill-forge-0.3.4.zip") is not None, "")
    _, _, changelog_tree = feishu.read_doc(args.changelog_doc)
    table = feishu.find_unique_table(changelog_tree, "插件包")
    row = feishu.find_unique_row(table, "业务锻造师（aquilair-skill-forge）")
    cells = [child for child in row if child.tag == "td"]
    check("工厂 A3 总览行版本格更新", feishu.visible_text(cells[1]).strip() == "v0.3.4",
          feishu.visible_text(cells[1]).strip())
