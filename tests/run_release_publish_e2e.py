"""发版同步飞书端到端自测：真发版走完整链路（预检→建节→打标签→推远程→飞书发布）再幂等重跑。

主要 Input（全部命令行传入，不写死在脚本里）：--changelog-doc / --install-doc 两篇验收靶
文档地址、--notify-type 与 --notify-id 通知目标、--identity 发送身份、--note-file 发版
要点文件（v0.6.1 版本节正文）。环境自建：系统临时目录里搭仓库与两个本地裸远程
（up 上游、mirror 镜像），配置指向验收靶，造 v0.6.0 基线标签（版本节正文随意）。
主要 Output：控制台打印发版完整输出、重跑输出、两份副本各阶段版本号、幂等键对比；
进程退出码 0 表示「命令按预期退出且重跑零写入」，不断言飞书文档内容细节（由总监工独立核对）。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径以复用飞书原语
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

# NOTE_BASELINE：v0.6.0 基线标签的版本节正文（随意内容，仅用于搭两标签环境）
NOTE_BASELINE = "- 基线版本：用于搭建两标签验收环境"
# PACK_SCRIPT / PACK_MANIFEST：仓库内假打包脚本与清单的相对路径（与发布配置一致）
PACK_SCRIPT = "plugins/ontology-forge/scripts/pack_workbuddy.py"
PACK_MANIFEST = "plugins/ontology-forge/.codebuddy-plugin/plugin.json"
# STEPS_TO_SYNC：文档同步步骤名清单（重跑时每步都应打印「已做过，跳过」；C 通知除外）
STEPS_TO_SYNC = ["A1 新条目", "A2 附件", "A3 总览表", "A4 总览标题", "B1 清单表",
                 "B2 更新说明", "B3 更新说明日期", "B4 安装步骤", "B5 现行形态段", "B6 附件区"]


# ===========一、仓库搭建==========
def _git(repo, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出。

    Args:
        repo: 目标仓库（或其父目录）路径。
        *args: git 子命令及其参数。check: 失败是否抛异常。
    Returns:
        去除首尾空白的标准输出。
    Raises:
        AssertionError: check=True 且命令失败时抛出。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败：{(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def _make_env(base: Path):
    """搭工作仓库与两个本地裸远程并完成初始同步（up 建立跟踪、mirror 同步）。

    Args:
        base: 环境根目录（已存在）。
    Returns:
        工作仓库路径。
    """
    repo = base / "repo"  # 工作仓库路径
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


def _pack_script() -> str:
    """生成假打包脚本源码（按同目录清单 version 在 --out 目录产出 aquilair-ontology-forge-<版本>.zip）。

    Returns:
        脚本源码文本。
    """
    return ('"""测试用假打包脚本：按同目录清单 version 产出安装包 zip。"""\n'
            'import argparse, json, sys\nfrom pathlib import Path\n\n\ndef main() -> int:\n'
            '    parser = argparse.ArgumentParser(); parser.add_argument("--out", required=True)\n'
            '    args = parser.parse_args()\n'
            '    manifest = Path(__file__).resolve().parents[1] / ".codebuddy-plugin" / "plugin.json"\n'
            '    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]\n'
            '    out = Path(args.out) / f"aquilair-ontology-forge-{version}.zip"\n'
            '    out.write_bytes(b"e2e fake package content")\n    print(f"打包完成 {out.name}")\n'
            '    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main())\n')


def _setup_repo(repo: Path, changelog_doc: str, install_doc: str, notify: dict) -> None:
    """搭建完整形态配置、假打包资产与 v0.6.0 基线标签，并同步两个远程。

    Args:
        repo: 工作仓库路径。changelog_doc: 版本记录验收靶地址。install_doc: 主文档验收靶地址。
        notify: 通知配置（target_type / target_id / identity / message_template）。
    """
    config = {
        "remotes": ["up", "mirror"], "label": "aquilair-ontology-forge",
        "changelog_doc_url": changelog_doc, "install_doc_url": install_doc,
        "record": {"group_heading": "本体锻造师记录：", "title_prefix": "本体锻造师"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（", "row_label": "本体锻造师（aquilair-ontology-forge）",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "aquilair-ontology-forge-",
                    "package_name_template": "aquilair-ontology-forge-{version_number}.zip",
                    "columns": {"package": 0, "version": 1, "content": 2}, "profile_lead": "本体锻造师",
                    "profile_body": "（WorkBuddy 专家卡「天鹰·本体实施专家」）：本体建模流水线 3 技能（八维需求探索 / 编译器 / 发布门禁）"
                                    "+ 需求探索记录 + 黄金范例随包，evals 回归全绿",
                    "note_heading_prefix": "更新说明（", "note_prefix": "②本体锻造师",
                    "note_template": "<p><b>②本体锻造师 {version}</b>——{notes}（见 3.2）</p>",
                    "install_step_prefix": "解压 aquilair-ontology-forge-", "current_state_prefix": "现行形态（"},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", PACK_SCRIPT, "--out", "{out_dir}"],
                       "manifest": PACK_MANIFEST},
                      {"type": "diffstat"}],
        "notify": notify,
    }
    _commit_file(repo, "release-publish.json", json.dumps(config, ensure_ascii=False),
                 "chore: 启用发版同步飞书配置")
    _commit_file(repo, PACK_SCRIPT, _pack_script(), "chore: 打包脚本")
    _commit_file(repo, PACK_MANIFEST,
                 json.dumps({"name": "ontology-forge", "version": "0.6.1"}, ensure_ascii=False),
                 "chore: 插件清单")
    changelog = f"## v0.6.0（2026-01-01）｜发版 tag `v0.6.0`\n{NOTE_BASELINE}\n"
    _commit_file(repo, "CHANGELOG.md", changelog, "chore(release): v0.6.0 基线")
    _git(repo, "tag", "v0.6.0")
    _git(repo, "push", "up", "master", "v0.6.0")
    _git(repo, "push", "mirror", "master", "v0.6.0")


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
                            env=env, timeout=600)
    return result.returncode, result.stdout + "\n" + result.stderr


# ===========二、端到端主流程==========
def main() -> int:
    """执行端到端自测并输出关键结果。

    Returns:
        进程退出码：0 表示命令按预期退出且重跑零写入；1 表示任一断言不成立。
    """
    parser = argparse.ArgumentParser(description="发版同步飞书端到端自测（只对验收靶副本做写操作）")
    parser.add_argument("--changelog-doc", required=True, help="版本记录验收靶文档地址")
    parser.add_argument("--install-doc", required=True, help="主文档验收靶地址")
    parser.add_argument("--notify-type", default="chat", help="通知目标类型（chat / user）")
    parser.add_argument("--notify-id", required=True, help="通知目标 id（oc_… / ou_…）")
    parser.add_argument("--identity", default="bot", help="通知发送身份（user / bot）")
    parser.add_argument("--note-file", required=True, help="v0.6.1 版本节正文文件（原样写入 CHANGELOG）")
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parent.parent),
                        help="被测脚本所在仓库根（默认测试文件上两级）")
    args = parser.parse_args()
    repo_root = Path(args.repo_root)  # 被测脚本所在仓库根
    release_record = repo_root / "tools" / "release" / "release_record.py"  # 发版脚本路径
    release_publish = repo_root / "tools" / "release" / "release_publish.py"  # 发布脚本路径
    note = Path(args.note_file).read_text(encoding="utf-8").strip()  # v0.6.1 版本节正文
    notify = {"target_type": args.notify_type, "target_id": args.notify_id, "identity": args.identity,
              "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n"
                                  "更新记录：{changelog_doc_url}\n安装包与说明：{install_doc_url}"}
    import release_publish_feishu as feishu  # 读副本版本号（只读）
    urls = (args.changelog_doc, args.install_doc)  # 两份验收靶地址
    failed = []  # 失败断言清单（非空即退出 1）
    with tempfile.TemporaryDirectory(prefix="release-e2e-") as tmp:
        repo = _make_env(Path(tmp))
        _setup_repo(repo, args.changelog_doc, args.install_doc, notify)
        print(f"====环境就绪====: {repo}（v0.6.0 基线已推 up 与 mirror，配置指向验收靶）")
        revisions = {}  # 版本号阶段快照（before / after_release / after_rerun）
        revisions["before"] = tuple(feishu.read_doc(url)[0] for url in urls)
        #   1. 真发版 v0.6.1（完整链路：预检 → 建版本节 → 打标签 → 推两远程 → 飞书发布）
        code1, out1 = _run_tool(repo, release_record, "--version", "v0.6.1", "--note", note)
        print("====发版命令完整输出====")
        print(out1)
        revisions["after_release"] = tuple(feishu.read_doc(url)[0] for url in urls)
        if code1 != 0:
            failed.append(f"发版退出码应为 0（实为 {code1}）")
        #   2. 幂等重跑 release_publish
        code2, out2 = _run_tool(repo, release_publish, "--version", "v0.6.1")
        print("====重跑 release_publish 完整输出====")
        print(out2)
        revisions["after_rerun"] = tuple(feishu.read_doc(url)[0] for url in urls)
        if code2 != 0:
            failed.append(f"重跑退出码应为 0（实为 {code2}）")
        #   3. 重跑的每个文档同步步骤都应是「已做过，跳过」
        not_skipped = [name for name in STEPS_TO_SYNC
                       if f"[{name}] 已做过，跳过" not in out2 and not any(
                           line.startswith(f"[{name} ") and "已做过，跳过" in line for line in out2.splitlines())]
        if not_skipped:
            failed.append(f"重跑时这些步骤未跳过：{'、'.join(not_skipped)}")
        #   4. 重跑前后两份副本版本号不变（零写入）
        if revisions["after_release"] != revisions["after_rerun"]:
            failed.append(f"重跑产生了文档写入：{revisions['after_release']} → {revisions['after_rerun']}")
        #   5. 两次运行幂等键相同（飞书同键重发不产生第二条）
        keys1 = re.findall(r"幂等键=([\w.-]+)", out1)
        keys2 = re.findall(r"幂等键=([\w.-]+)", out2)
        if not keys1 or keys1 != keys2:
            failed.append(f"幂等键不一致或缺失：发版={keys1} 重跑={keys2}")
    print("====两份验收靶各阶段版本号====")
    for stage, values in revisions.items():
        print(f"  {stage}: 版本记录={values[0]} 主文档={values[1]}")
    print(f"====幂等键====: 发版={keys1} 重跑={keys2}（相同即不会产生第二条通知）")
    if failed:
        print("====端到端自测失败====")
        for item in failed:
            print(f"  {item}")
        return 1
    print("====端到端自测通过====: 发版退出 0、重跑退出 0、重跑每步跳过、版本号零变化、幂等键一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
