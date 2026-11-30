"""hub 多包发版同步飞书端到端自测：多包线与业务锻造师③线在验收靶副本上走全链。

主要 Input（全部命令行传入）：--changelog-doc / --install-doc 两篇验收靶副本地址、
--notify-chat 通知群、--identity 通知身份（默认 bot）、--hub-repo（hub 仓根，默认
被测仓同父目录下的 aquilair-business-hub，用于取真实打包脚本）。环境自建：系统临时
目录里分别搭 hub 多包形态夹具仓（四包骨架 + 技能 + .mcp.json + 知识快照 + 标签内
真实打包脚本 + e2e 专用 label）与技能工厂③线夹具仓（真实打包脚本 + 单包完整形态），
各自配两个本地裸远程。
主要 Output：控制台打印两条发版完整输出、重跑输出、逐项断言结果、两份副本各阶段
版本号；结束时以 bot 身份撤回本次全部测试消息并删除两份验收靶副本（授权前缀）。
进程退出码 0 = 全部断言通过且清理完成。
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools 导入路径以复用飞书原语
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import release_publish_feishu as feishu  # 读副本版本号/内容断言、撤回消息（只读与清理写）
from release_publish import plain_notes  # 复算 notes_plain 供文档内容断言

# STEPS_TO_SYNC：文档同步步骤名清单（重跑时每步都应打印「已做过，跳过」；C 通知除外）
STEPS_TO_SYNC = ["A1 新条目", "A2 附件", "A3 总览表", "A4 总览标题", "B1 清单表",
                 "B2 更新说明", "B3 更新说明日期", "B4 安装步骤", "B5 现行形态段", "B6 附件区"]
# NOTE_HUB / NOTE_FORGE：两条发版的版本节正文（--note 传入，release_record 建节用）
NOTE_HUB = "- 多包 e2e：fnb 专家包升 v1.3.1（mfg / launch / xgimi 版本不变）"
NOTE_FORGE = "- 工厂线 e2e：aquilair-skill-forge v0.3.4（打包脚本随标签验证）"
# HUB_PACKAGES：hub 夹具四包规格（名称 / 基线版本 / 本次版本 / 挂载技能）
HUB_PACKAGES = [
    ("fnb-inventory-analyst", "1.3.0", "1.3.1", ["skill-fnb-analysis", "skill-data-delivery"]),
    ("mfg-transfer-planner", "1.3.0", "1.3.0", ["skill-mfg-transfer", "skill-data-delivery"]),
    ("launch-poc-advisor", "1.3.0", "1.3.0", ["skill-fnb-analysis"]),
    ("xgimi-supply-demand-balancer", "1.1.0", "1.1.0", ["skill-data-delivery"]),
]
# COMPOSITE_OLD / COMPOSITE_NEW：发版前后的组合版本（与 HUB_PACKAGES 对应，断言用）
COMPOSITE_OLD = "v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）"
COMPOSITE_NEW = "v1.3.1（fnb）＋ v1.3.0（mfg / launch）＋ v1.1.0（xgimi）"
failed = []  # 失败断言清单（非空即退出 1）


# ===========一、通用辅助===========
def _git(repo, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出（strip 后）。

    Args:
        repo: 目标仓库（或其父目录）路径。*args: git 子命令及参数。
        check: False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出。
    Raises:
        AssertionError: check=True 且命令失败时抛出（环境问题即失败证据）。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败：{(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def _commit_file(repo: Path, filename: str, content: str, message: str) -> None:
    """写一个文件并提交。

    Args:
        repo: 工作仓库路径。filename: 相对仓库根文件名。
        content: 文件内容。message: 提交说明。
    """
    path = repo / filename  # 目标文件路径
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")
    _git(repo, "add", filename)
    _git(repo, "commit", "-m", message)


def _run_tool(repo: Path, script: Path, *args: str) -> tuple:
    """以子进程运行被测脚本（cwd=repo，--repo .），返回 (退出码, 合并输出)。

    Args:
        repo: 工作仓库路径（子进程 cwd）。script: 被测脚本路径。*args: 附加参数。
    Returns:
        (退出码, stdout+stderr 合并文本)。
    """
    env = dict(os.environ, PYTHONIOENCODING="utf-8")  # 强制子进程 stdio 用 UTF-8
    result = subprocess.run([sys.executable, str(script), "--repo", ".", *args], cwd=str(repo),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=900)
    return result.returncode, result.stdout + "\n" + result.stderr


def check(name: str, ok: bool, detail: str = "") -> None:
    """记录一条断言结果：失败即进入 failed 清单（最终统一报告）。

    Args:
        name: 断言名。ok: 断言结论。detail: 失败证据补充。
    """
    print(f"  {'PASS' if ok else 'FAIL'} {name}" + (f" ({detail[:260]})" if detail and not ok else ""))
    if not ok:
        failed.append(f"{name}：{detail[:260]}")


def _make_env(base: Path) -> Path:
    """在给定目录搭工作仓库与两个本地裸远程并完成初始同步。

    Args:
        base: 环境根目录（已存在）。
    Returns:
        工作仓库路径。
    """
    repo = base / "repo"  # 工作仓库路径
    base.mkdir(parents=True, exist_ok=True)  # git -C 要求目录先存在（hub/forge 子目录由本函数创建）
    for init_args in (["init", "-b", "master", "repo"], ["init", "--bare", "up.git"],
                      ["init", "--bare", "mirror.git"]):
        _git(base, *init_args)
    for cfg_args in (["config", "user.name", "forge-test"], ["config", "user.email", "forge-test@example.com"],
                     ["config", "core.autocrlf", "false"]):
        _git(repo, *cfg_args)
    _git(repo, "remote", "add", "up", str(base / "up.git"))
    _git(repo, "remote", "add", "mirror", str(base / "mirror.git"))
    _commit_file(repo, "README.md", "端到端验收仓库\n", "chore: 初始提交")
    _git(repo, "push", "-u", "up", "master")  # 建立上游跟踪（配置校验要求）
    _git(repo, "push", "mirror", "master")
    return repo


# ===========二、hub 多包夹具===========
def _hub_config(changelog_doc: str, install_doc: str, notify_chat: str, label: str) -> dict:
    """构造 hub 多包形态的完整发布配置（e2e 专用 label 每轮带时间戳，指向验收靶副本）。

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
                    "profile_lead": "业务应用",
                    "profile_body": "（四独立专家包）：一域一独立专家（无主理人中转），6 个业务技能 + 知识快照 + MCP 配置；支持一键安装链接（见 3.1 四条）",
                    "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
                    "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
                    "current_state_prefix": "现行形态（",
                    "packages": [
                        {"manifest": f"workbuddy/experts-src/{name}/plugin.json",
                         "package_name_template": f"{name}-{{version_number}}.zip"}
                        for name, _, _, _ in HUB_PACKAGES
                    ]},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", "tools/pack_workbuddy.py", "--out", "{out_dir}"],
                       "manifest": "workbuddy/experts-src/fnb-inventory-analyst/plugin.json"},
                      {"type": "diffstat"}],
        "notify": {"target_type": "chat", "target_id": notify_chat, "identity": "bot",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n"
                                       "源码快照、四专家安装包与改动清单见《版本与更新记录》：{changelog_doc_url}\n\n"
                                       "提醒：主文档 3.1 节一键安装链接需重新分享。"},
    }


def setup_hub_fixture(repo: Path, args, today: str) -> None:
    """搭 hub 多包形态夹具仓：骨架 / 技能 / MCP / 知识快照 / 真实打包脚本 / 配置 / 基线标签。

    Args:
        repo: 夹具工作仓库路径。args: 命令行参数（文档地址、通知群、hub 仓根）。
        today: 今日日期（CHANGELOG 基线节不用，发版节由 release_record 生成）。
    """
    #   1. 四包骨架与技能实体、MCP 配置、知识快照
    for name, version, _, skills in HUB_PACKAGES:
        _commit_file(repo, f"workbuddy/experts-src/{name}/plugin.json", json.dumps({
            "name": name, "version": version, "expertType": "agent", "agentName": name,
            "avatar": "avatars/expert.jpg", "agents": [f"./agents/{name}.md"],
            "skills": [f"./skills/{skill}" for skill in skills]}, ensure_ascii=False), "chore: 包清单")
        _commit_file(repo, f"workbuddy/experts-src/{name}/README.md", f"# {name}\n", "chore: 包 README")
        _commit_file(repo, f"workbuddy/experts-src/{name}/agents/{name}.md", f"# {name} 人设\n", "chore: 人设")
        _commit_file(repo, f"workbuddy/experts-src/{name}/avatars/expert.jpg", "", "chore: 头像")
    for skill in ("skill-fnb-analysis", "skill-mfg-transfer", "skill-data-delivery"):
        _commit_file(repo, f"plugins/business-hub/skills/{skill}/SKILL.md", f"# {skill}\n", "chore: 技能")
        _commit_file(repo, f"plugins/business-hub/skills/{skill}/scripts/run.py", "print('ok')\n", "chore: 技能脚本")
    _commit_file(repo, "plugins/business-hub/.mcp.json",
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


def run_hub_release(repo: Path, args) -> None:
    """升版 fnb 并发版 v0.8.0（真实发版链：预检→建节→打标签→推远程→飞书发布）并逐项断言。

    Args:
        repo: hub 夹具工作仓库路径。args: 命令行参数。
    """
    today = date.today().isoformat()  # 发版日期（release_record 取当天）
    fnb_manifest = json.loads((repo / "workbuddy/experts-src/fnb-inventory-analyst/plugin.json")
                              .read_text(encoding="utf-8"))
    fnb_manifest["version"] = "1.3.1"  # 本次升版的包版本
    _commit_file(repo, "workbuddy/experts-src/fnb-inventory-analyst/plugin.json",
                 json.dumps(fnb_manifest, ensure_ascii=False, indent=2), "chore: fnb 升 1.3.1")
    release_record = REPO_ROOT / "tools" / "release_record.py"  # 发版脚本路径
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
    check("hub B1 内容格重写为固定简介", content_text.startswith("业务应用（四独立专家包）：一域一独立专家"), content_text[:80])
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


def rerun_hub_publish(repo: Path, args) -> None:
    """同一夹具重跑 release_publish v0.8.0：断言全部跳过、零写入、通知不重发。

    Args:
        repo: hub 夹具工作仓库路径。args: 命令行参数（文档地址）。
    """
    release_publish = REPO_ROOT / "tools" / "release_publish.py"  # 发布脚本路径
    revisions_before = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    code, out = _run_tool(repo, release_publish, "--version", "v0.8.0")
    print("====hub 重跑 release_publish 完整输出====")
    print(out)
    check("hub 重跑退出码为 0", code == 0, f"退出码={code}")
    not_skipped = [name for name in STEPS_TO_SYNC
                   if not any(line.startswith(f"[{name}") and "已做过，跳过" in line
                              for line in out.splitlines())]
    check("hub 重跑全部文档步骤跳过", not not_skipped, f"未跳过={not_skipped}")
    revisions_after = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    check("hub 重跑零写入（两副本版本号不变）", revisions_before == revisions_after,
          f"前={revisions_before} 后={revisions_after}")
    check("hub 重跑同幂等键发送（同键不产生第二条）", f"{args.hub_label}-v0.8.0" in out, "")


# ===========三、技能工厂③线夹具===========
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
                      {"type": "command", "command": ["{python}", "tools/pack_workbuddy.py", "--out", "{out_dir}"],
                       "manifest": "plugins/skill-forge/.codebuddy-plugin/plugin.json"},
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
    _commit_file(repo, "plugins/skill-forge/.codebuddy-plugin/plugin.json",
                 json.dumps({"name": "aquilair-skill-forge", "version": "0.3.3"}), "chore: 插件清单")
    _commit_file(repo, "plugins/skill-forge/agents/forge.md", "# 业务锻造师\n", "chore: 人设")
    _commit_file(repo, "plugins/skill-forge/avatars/expert.jpg", "", "chore: 头像")
    for skill in ("skill-create", "skill-eval"):
        _commit_file(repo, f"plugins/skill-forge/skills/{skill}/SKILL.md", f"# {skill}\n", "chore: 技能")
    _commit_file(repo, "plugins/skill-forge/tools/pack.py", "print('ok')\n", "chore: 插件工具")
    forge_pack = (REPO_ROOT / "tools" / "pack_workbuddy.py").read_text(encoding="utf-8")
    _commit_file(repo, "tools/pack_workbuddy.py", forge_pack, "chore: 打包脚本（工厂仓真实实现）")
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


def run_forge_release(repo: Path, args) -> None:
    """升版并发 v0.3.4，断言业务锻造师③线全链在副本上走通（含标签内打包脚本）。

    Args:
        repo: 工厂夹具工作仓库路径。args: 命令行参数。
    """
    manifest_path = "plugins/skill-forge/.codebuddy-plugin/plugin.json"  # 清单相对路径
    manifest = json.loads((repo / manifest_path).read_text(encoding="utf-8"))
    manifest["version"] = "0.3.4"  # 本次发版版本（与标签一致，单包校验要求）
    _commit_file(repo, manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2),
                 "chore: 升版 0.3.4")
    release_record = REPO_ROOT / "tools" / "release_record.py"  # 发版脚本路径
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


# ===========四、清理（撤回测试消息、删除验收靶）===========
def cleanup(args, t_start: datetime) -> None:
    """撤回本次 e2e 时间窗口内发出的全部测试通知（bot 身份）并删除两份验收靶副本。

    匹配按「发送者 = bot + create_time 落在本轮窗口内」——post 消息的 content 在
    落库后经 lark-cli 读取会变为占位符，按内容匹配不可靠；分钟级时间戳区分两条通知。

    Args:
        args: 命令行参数（通知群、两靶地址、两线 label）。
        t_start: 本轮 e2e 开始时刻（窗口起点，含 1 分钟时钟余量）。
    """
    payload = feishu._run_cli(["im", "+chat-messages-list", "--chat-id", args.notify_chat,
                               "--order", "desc", "--page-size", "50", "--no-reactions",
                               "--page-all"], identity="user")
    window = []  # 窗口内本 bot 发出的未删消息 (message_id, create_time, deleted)
    for item in payload["data"]["messages"]:
        sender = item.get("sender") or {}  # 发送者（bot 消息 id_type 为 app_id）
        created = datetime.strptime(item.get("create_time", ""), "%Y-%m-%d %H:%M")
        #   create_time 是分钟级截断：窗口起点前移 1 分钟，避免发送时刻的秒数被截断而漏抓
        if sender.get("id_type") == "app_id" and created >= t_start - timedelta(minutes=1) \
                and item.get("deleted") != "True":
            window.append((item["message_id"], item.get("create_time"), item.get("deleted")))
    check("测试通知恰两条且重跑不重发（hub 一条、工厂一条）", len(window) == 2,
          f"命中={len(window)} {window}")
    for message_id, created, _ in window:
        #   --yes：工作令明确授权撤回本次 e2e 测试消息（bot 为群主），高危确认随令生效
        result = feishu._run_cli(["im", "messages", "delete", "--message-id", message_id, "--yes"],
                                 identity="bot")
        print(f"====撤回测试消息====: {message_id}（创建 {created}，ok={result.get('ok')}）")
    for doc_url in (args.changelog_doc, args.install_doc):
        token = doc_url.rstrip("/").rsplit("/", 1)[-1]  # 从 docx URL 提取文件 token
        #   --yes：工作令明确授权删除「【验收靶·可删】」前缀副本，高危确认随令生效
        result = feishu._run_cli(["drive", "+delete", "--file-token", token, "--type", "docx", "--yes"],
                                 identity="user")
        print(f"====删除验收靶====: {token}（ok={result.get('ok')}）")
        check(f"删除验收靶 {token}", result.get("ok") is True, str(result)[:200])


# ===========五、主流程===========
def main() -> int:
    """执行多包与③线端到端自测：发版 → 断言 → 重跑 → 清理。

    Returns:
        进程退出码：0 = 全部断言通过且清理完成；1 = 存在失败断言。
    """
    parser = argparse.ArgumentParser(description="hub 多包与业务锻造师③线发版同步飞书端到端自测（只写验收靶副本）")
    parser.add_argument("--changelog-doc", required=True, help="版本记录验收靶副本地址")
    parser.add_argument("--install-doc", required=True, help="主文档验收靶副本地址")
    parser.add_argument("--notify-chat", required=True, help="通知群 id（oc_…）")
    parser.add_argument("--identity", default="bot", help="通知发送身份（user / bot）")
    parser.add_argument("--hub-repo", default=None,
                        help="hub 仓根（默认被测仓同父目录下的 aquilair-business-hub）")
    args = parser.parse_args()
    if not args.hub_repo:  # hub 仓根缺省：与被测仓同父目录（同名固定仓库名，非配置类常量）
        args.hub_repo = REPO_ROOT.parent / "aquilair-business-hub"
    #   e2e 专用 label 每轮带时间戳后缀：幂等键跨轮隔离（实测撤回后的同键发送会命中已删消息，
    #   复用 label 会让下一轮通知静默不发出），也保证真实 label 的幂等键不被测试消息污染
    stamp = datetime.now().strftime("%m%d%H%M")  # 时间戳后缀（月日时分，6 位）
    args.hub_label = f"aquilair-business-hub-e2e-{stamp}"
    args.forge_label = f"aquilair-skill-forge-e2e-{stamp}"
    t_start = datetime.now()  # 本轮窗口起点（撤回匹配用）
    revisions = {}  # 两份副本各阶段版本号（before / after_hub / after_forge）
    try:
        with tempfile.TemporaryDirectory(prefix="release-e2e-hub-") as tmp:
            base = Path(tmp)  # 环境根目录（结束自动清理）
            hub_repo = _make_env(base / "hub")
            setup_hub_fixture(hub_repo, args, date.today().isoformat())
            revisions["before"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
            run_hub_release(hub_repo, args)
            revisions["after_hub"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
            rerun_hub_publish(hub_repo, args)
            forge_repo = _make_env(base / "forge")
            setup_forge_fixture(forge_repo, args)
            run_forge_release(forge_repo, args)
            revisions["after_forge"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    finally:
        print("====两份验收靶各阶段版本号====")
        for stage, values in revisions.items():
            print(f"  {stage}: 版本记录={values[0]} 主文档={values[1]}")
        print("====清理：撤回测试消息与删除验收靶====")
        try:
            cleanup(args, t_start)
        except Exception as exc:  # 清理失败必须如实暴露，不掩盖
            failed.append(f"清理失败：{type(exc).__name__}: {exc}")
            print(f"====清理失败====: {type(exc).__name__}: {exc}")
    if failed:
        print("====端到端自测失败====")
        for item in failed:
            print(f"  {item}")
        return 1
    print("====端到端自测通过====: 多包线全链 + 幂等重跑零写入 + 工厂③线全链 + 清理完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
