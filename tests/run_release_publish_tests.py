"""发版同步飞书测试：版本节解析、notes_plain、工件产出、配置校验、幂等键与不触发发布。

主要 Input：tools/release_publish*.py（函数级导入与 sys.executable 子进程运行）；
每个用例在系统临时目录自建三仓环境——工作仓库 repo + 裸仓库 up.git/mirror.git，
远程名 up（上游）与 mirror（镜像），配置启用（完整形态 release-publish.json），
造 v0.6.0 / v0.6.1 两个发版标签与假的打包脚本、清单。T7 使用第八节的两个验收靶
文档地址真读（只读，不写）；其余用例不碰飞书。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====发版同步飞书测试通过/失败==== 定界）；
进程退出码全过为 0、任一 FAIL 为 1。全程只在系统临时目录建仓写文件，不碰任何真实仓库。
"""

import json
import os
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入两个导入路径：
# 根路径与 tools 路径都要注入——release_publish*.py 内部按 tools 目录惯例裸导入，
# 测试用同一裸模块名引用，保证与子进程运行时是同一套模块实例
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools"))

from release_config import ReleaseConfigError, load_release_config
from release_publish import (build_artifacts, composite_version, export_snapshot, plain_notes,
                             previous_release_tag, read_version_section,
                             resolve_package_name, verify_publish_ready)
from release_publish_docs import (ReleasePublishError, build_idempotency_key,
                                  step_a3, step_b4, step_b5, step_b6)
from release_publish_docs_multi import _b1_package_cell_multi, _b1_version_cell_multi
import release_publish_feishu as feishu

# PUBLISH / RELEASE_RECORD：被测脚本路径（子进程运行对象）
PUBLISH = REPO_ROOT / "tools" / "release_publish.py"
RELEASE_RECORD = REPO_ROOT / "tools" / "release_record.py"
# PACK_SCRIPT / PACK_MANIFEST：仓库内假打包脚本与清单的相对路径（与正式配置一致）
PACK_SCRIPT = "plugins/ontology-forge/scripts/pack_workbuddy.py"
PACK_MANIFEST = "plugins/ontology-forge/.codebuddy-plugin/plugin.json"
# PACK_SCRIPT_MULTI：多包假打包脚本相对路径（hub 形态，与正式配置一致）
PACK_SCRIPT_MULTI = "tools/pack_workbuddy.py"
# NOTE_V061：v0.6.1 默认版本节正文（多行列表，含加粗/反引号/链接各形态）
NOTE_V061 = ("- 飞书发布联调版：**新增** release_publish 三个模块\n"
             "- 支持工件上传与通知幂等\n- 修复 `dry-run` 的判断\n"
             "- 参考 [发版说明](https://example.com/notes)")


# ===========一、测试环境搭建==========
def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出。

    Args:
        repo: 目标仓库（或其父目录）路径。
        *args: git 子命令及其参数。
        check: 为 False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出；check=False 且失败时返回空串。
    Raises:
        AssertionError: check=True 且命令失败时抛出（环境问题即 FAIL）。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败：{(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


# Env：一个用例的三仓环境——base 环境根目录、repo 工作仓库、up 上游裸仓库、mirror 镜像裸仓库
Env = namedtuple("Env", "base repo up mirror")


def _make_env(base: Path) -> Env:
    """在给定目录下建三仓并完成初始提交与双远程同步（与远程一致性测试同构）。

    Args:
        base: 环境根目录（已存在）。
    Returns:
        组装好的 Env。
    """
    env = Env(base, base / "repo", base / "up.git", base / "mirror.git")
    for init_args in (["init", "-b", "master", "repo"], ["init", "--bare", "up.git"], ["init", "--bare", "mirror.git"]):
        _git(base, *init_args)
    for cfg_args in (["config", "user.name", "forge-test"], ["config", "user.email", "forge-test@example.com"],
                     ["config", "core.autocrlf", "false"]):
        _git(env.repo, *cfg_args)
    _git(env.repo, "remote", "add", "up", str(env.up))
    _git(env.repo, "remote", "add", "mirror", str(env.mirror))
    _commit_file(env.repo, "README.md", "测试仓库\n", "chore: 初始提交")
    _git(env.repo, "push", "-u", "up", "master")
    _git(env.repo, "push", "mirror", "master")
    return env


@contextmanager
def temp_env(prefix: str):
    """在系统临时目录建三仓环境，用完整体清理。

    Args:
        prefix: 临时目录前缀（用例标识）。
    Yields:
        组装并完成初始同步的 Env。
    """
    with tempfile.TemporaryDirectory(prefix=prefix) as tmp:
        yield _make_env(Path(tmp))


def _commit_file(repo: Path, filename: str, content: str, message: str) -> str:
    """写一个文件并提交，返回提交后 HEAD 完整 SHA。

    Args:
        repo: 工作仓库路径。filename: 相对仓库根的文件名。
        content: 文件内容。message: 提交说明。
    Returns:
        HEAD 完整 SHA。
    """
    path = repo / filename  # 目标文件路径
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")
    _git(repo, "add", filename)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _full_config(changelog_url="https://fake.example/docx/ChangelogFake",
                 install_url="https://fake.example/docx/InstallFake", notify=None) -> dict:
    """构造一份完整合法的发布配置（可按需覆盖文档地址与通知目标）。

    Args:
        changelog_url: 版本记录文档地址。install_url: 主文档地址。
        notify: 覆盖 notify 对象；None 用占位目标（不碰飞书）。
    Returns:
        配置字典。
    """
    return {
        "remotes": ["up", "mirror"], "label": "aquilair-ontology-forge",
        "changelog_doc_url": changelog_url, "install_doc_url": install_url,
        "record": {"group_heading": "本体锻造师记录：", "title_prefix": "本体锻造师"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（", "row_label": "本体锻造师（aquilair-fde）",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "aquilair-fde-",
                    "package_name_template": "aquilair-fde-{version_number}.zip",
                    "columns": {"package": 0, "version": 1, "content": 2}, "profile_lead": "本体锻造师",
                    "profile_body": "（WorkBuddy 专家卡「天鹰·本体实施专家」）：本体建模流水线技能",
                    "note_heading_prefix": "更新说明（", "note_prefix": "②本体锻造师",
                    "note_template": "<p><b>②本体锻造师 {version}</b>——{notes}（见 3.2）</p>",
                    "install_step_prefix": "解压 aquilair-fde-", "current_state_prefix": "现行形态（"},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", PACK_SCRIPT, "--out", "{out_dir}"],
                       "manifest": PACK_MANIFEST},
                      {"type": "diffstat"}],
        "notify": notify or {"target_type": "user", "target_id": "ou_test_placeholder", "identity": "user",
                             "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"},
    }


def _pack_script(mode: str) -> str:
    """生成假打包脚本源码（ok 正常产出 / fail 非零退出 / none 不产出文件）。

    Args:
        mode: 脚本行为模式。
    Returns:
        脚本源码文本。
    """
    body = {"ok": '    out = Path(args.out) / f"aquilair-fde-{version}.zip"\n'
                  '    out.write_bytes(b"fake package content")\n    print(f"打包完成 {out.name}")\n',
            "fail": '    print("模拟打包失败：磁盘空间不足")\n    sys.exit(2)\n',
            "none": '    print("运行结束但没有产出文件")\n'}[mode]  # 各模式的函数体
    return ('"""测试用假打包脚本：按同目录清单 version 产出安装包 zip。"""\n'
            'import argparse, json, sys\nfrom pathlib import Path\n\n\ndef main() -> int:\n'
            '    parser = argparse.ArgumentParser(); parser.add_argument("--out", required=True)\n'
            '    args = parser.parse_args()\n'
            '    manifest = Path(__file__).resolve().parents[1] / ".codebuddy-plugin" / "plugin.json"\n'
            '    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]\n'
            + body + '    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main())\n')


def _write_full_config(env: Env, config: dict) -> None:
    """把完整配置写进仓库根并提交、同步两个远程（配置入库的真实形态）。

    Args:
        env: 三仓环境。config: 配置字典。
    """
    _commit_file(env.repo, "release-publish.json", json.dumps(config, ensure_ascii=False),
                 "chore: 启用发版同步飞书配置")
    _git(env.repo, "push", "up", "master")
    _git(env.repo, "push", "mirror", "master")


def _make_release_tags(env: Env, notes_v061: str = NOTE_V061, manifest_version: str = "0.6.1",
                       pack_mode: str = "ok", push_mirror: bool = True) -> None:
    """造 v0.6.0 与 v0.6.1 两个发版标签（各自有 CHANGELOG 版本节）并推远程。

    Args:
        env: 三仓环境（配置须已提交）。notes_v061: v0.6.1 版本节正文。
        manifest_version: 清单里的 version 字段（负面用例可故意写错）。
        pack_mode: 假打包脚本行为模式（ok / fail / none）。
        push_mirror: False 时 v0.6.1 标签不推 mirror（造远程缺失场景）。
    """
    _commit_file(env.repo, PACK_SCRIPT, _pack_script(pack_mode), "chore: 打包脚本")
    _commit_file(env.repo, PACK_MANIFEST,
                 json.dumps({"name": "ontology-forge", "version": manifest_version}, ensure_ascii=False),
                 "chore: 插件清单")
    changelog = "## v0.6.0（2026-01-01）｜发版 tag `v0.6.0`\n- 基线版本\n"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.0")
    _git(env.repo, "tag", "v0.6.0")
    changelog = f"## v0.6.1（2026-01-02）｜发版 tag `v0.6.1`\n{notes_v061}\n\n{changelog}"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.1")
    _git(env.repo, "tag", "v0.6.1")
    _git(env.repo, "push", "up", "master", "v0.6.0", "v0.6.1")
    if push_mirror:
        _git(env.repo, "push", "mirror", "master", "v0.6.0", "v0.6.1")


def _setup_full(env: Env, notes_v061: str = NOTE_V061, manifest_version: str = "0.6.1",
                pack_mode: str = "ok", push_mirror: bool = True, config: dict | None = None) -> None:
    """一步到位：完整配置 + 假打包资产 + 两个发版标签（标准测试环境）。

    Args:
        env: 三仓环境。notes_v061 / manifest_version / pack_mode / push_mirror: 透传给 _make_release_tags。
        config: 覆盖配置；None 用默认完整配置。
    """
    _write_full_config(env, config or _full_config())
    _make_release_tags(env, notes_v061, manifest_version, pack_mode, push_mirror)


def _run_tool(repo: Path, script: Path, *args: str) -> tuple:
    """以子进程运行被测脚本（cwd=repo，--repo .），返回 (退出码, 合并输出)。

    Args:
        repo: 工作仓库路径（子进程 cwd）。script: 被测脚本路径。*args: 附加命令行参数。
    Returns:
        (退出码, stdout+stderr 合并文本)。
    """
    env = dict(os.environ, PYTHONIOENCODING="utf-8")  # 强制子进程 stdio 用 UTF-8
    result = subprocess.run([sys.executable, str(script), "--repo", ".", *args], cwd=str(repo),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=180)
    return result.returncode, result.stdout + "\n" + result.stderr


def _expect_error(check, name: str, keyword: str, action) -> None:
    """执行 action 并断言抛出含关键字的 ReleasePublishError。

    Args:
        check: 断言上报回调。name: 断言名。keyword: 异常消息必须含的关键字。
        action: 待执行的可调用（预期抛 ReleasePublishError）。
    """
    try:
        action()
        check(f"{name}抛 ReleasePublishError", False, "未抛异常")
    except ReleasePublishError as exc:
        check(f"{name}抛 ReleasePublishError", keyword in str(exc), str(exc)[:200])


def _snapshot_repo(env: Env) -> tuple:
    """取仓库不变量快照（HEAD、全部标签、CHANGELOG 全文），供无副作用断言。

    Args:
        env: 三仓环境。
    Returns:
        (HEAD SHA, 标签清单文本, CHANGELOG 全文或 None)。
    """
    changelog = env.repo / "CHANGELOG.md"  # CHANGELOG 文件路径
    return (_git(env.repo, "rev-parse", "--verify", "refs/heads/master"), _git(env.repo, "tag", "--list"),
            changelog.read_text(encoding="utf-8") if changelog.exists() else None)


def _artifacts_in_temp(env: Env) -> list:
    """在临时目录里对环境仓库跑完整工件产出（负面用例的执行体）。

    Args:
        env: 三仓环境。
    Returns:
        工件路径列表。
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        snapshot = export_snapshot(env.repo, workdir, "v0.6.1")
        artifacts_dir = workdir / "artifacts"  # 工件输出目录
        artifacts_dir.mkdir()
        return build_artifacts(env.repo, snapshot, artifacts_dir, _full_config(),
                               "v0.6.1", previous_release_tag(env.repo, "v0.6.1"))


# ===========二、T1~T5 函数级用例==========
def case_t1(check) -> None:
    """T1 版本节解析：列表/单段正文、版本不存在、正文为空、读标签而非工作区。"""
    with temp_env("pub-t1-") as env:
        _setup_full(env)
        date, notes = read_version_section(env.repo, "v0.6.1")
        check("日期取自标题行", date == "2026-01-02", date)
        check("多行列表正文读出", notes.startswith("- 飞书发布联调版"), notes[:40])
        _expect_error(check, "版本不存在", "版本节", lambda: read_version_section(env.repo, "v9.9.9"))
        with temp_env("pub-t1b-") as env2:
            _setup_full(env2, notes_v061="单段正文发版要点")
            _, notes2 = read_version_section(env2.repo, "v0.6.1")
            check("单段正文原样返回", notes2 == "单段正文发版要点", notes2)
        with temp_env("pub-t1c-") as env3:
            _setup_full(env3, notes_v061="   ")
            _expect_error(check, "正文为空", "正文为空", lambda: read_version_section(env3.repo, "v0.6.1"))
        (env.repo / "CHANGELOG.md").write_text("工作区被改掉\n", encoding="utf-8")
        _, notes4 = read_version_section(env.repo, "v0.6.1")
        check("读标签内容不受工作区影响", notes4.startswith("- 飞书发布联调版"), notes4[:40])


def case_t2(check) -> None:
    """T2 notes_plain：列表连接、去标记、链接留字、单段原样。"""
    markdown = ("- **一**：要点`code`\n- 二见[文档](https://example.com/a)\n"
                "> 三引用\n1. 四编号\n2) 五括号\n")
    expected = "一：要点code；二见文档；三引用；四编号；五括号"
    check("多行列表以「；」连接并去标记", plain_notes(markdown) == expected, plain_notes(markdown))
    check("单段正文原样", plain_notes("纯文本一段要点") == "纯文本一段要点", "")
    check("空行被去掉", plain_notes("- 甲\n\n- 乙") == "甲；乙", plain_notes("- 甲\n\n- 乙"))


def case_t3(check) -> None:
    """T3 工件：快照清单、diffstat、打包工件与清单校验、各负面路径。"""
    with temp_env("pub-t3-") as env:
        _setup_full(env)
        check("上一发版标签为 v0.6.0", previous_release_tag(env.repo, "v0.6.1") == "v0.6.0", "")
        with tempfile.TemporaryDirectory() as tmp:
            workdir, artifacts_dir = Path(tmp), Path(tmp) / "artifacts"  # 临时工作与工件目录
            artifacts_dir.mkdir()
            snapshot = export_snapshot(env.repo, workdir, "v0.6.1")
            artifacts = build_artifacts(env.repo, snapshot, artifacts_dir, _full_config(), "v0.6.1", "v0.6.0")
            with zipfile.ZipFile(artifacts_dir / "aquilair-ontology-forge-v0.6.1-src.zip") as archive:
                names = {name for name in archive.namelist() if not name.endswith("/")}  # 文件条目（排除目录条目）
            expected = {f"aquilair-ontology-forge-v0.6.1/{name}"
                        for name in _git(env.repo, "ls-tree", "-r", "--name-only", "v0.6.1").splitlines()}
            check("源码快照清单等于 ls-tree+前缀", names == expected,
                  f"多={sorted(names - expected)[:3]} 少={sorted(expected - names)[:3]}")
            check("快照不含 .git", not any(".git" in name for name in names), "")
            diffstat = (artifacts_dir / "aquilair-ontology-forge-v0.6.1-diffstat.txt").read_text(encoding="utf-8")
            check("diffstat 含两标签间改动文件", "CHANGELOG.md" in diffstat, diffstat[:120])
            packaged = [a for a in artifacts if a.name.startswith("aquilair-fde-")]
            check("打包工件产出", len(packaged) == 1 and packaged[0].is_file(), f"{[a.name for a in artifacts]}")
    with temp_env("pub-t3b-") as env2:  # 清单版本与标签不一致
        _setup_full(env2, manifest_version="9.9.9")
        _expect_error(check, "清单版本不一致", "不一致", lambda: _artifacts_in_temp(env2))
    with temp_env("pub-t3c-") as env3:  # 打包脚本非零退出（消息含其输出）
        _setup_full(env3, pack_mode="fail")
        _expect_error(check, "打包脚本非零", "模拟打包失败", lambda: _artifacts_in_temp(env3))
    with temp_env("pub-t3d-") as env4:  # 打包脚本不产出文件
        _setup_full(env4, pack_mode="none")
        _expect_error(check, "打包无产出", "没有在工件目录产出", lambda: _artifacts_in_temp(env4))
    with temp_env("pub-t3e-") as env5:  # 只有一个发版标签
        _write_full_config(env5, _full_config())
        _make_release_tags(env5)
        _git(env5.repo, "tag", "-d", "v0.6.0")
        _expect_error(check, "找不到上一发版标签", "找不到上一发版标签",
                      lambda: previous_release_tag(env5.repo, "v0.6.1"))
    with temp_env("pub-t3f-") as env6:  # 标签未推到某个远程
        _setup_full(env6, push_mirror=False)
        _expect_error(check, "标签未推远程", "未在全部远程一致",
                      lambda: verify_publish_ready(env6.repo, _full_config(), "v0.6.1"))


def case_t4(check) -> None:
    """T4 配置校验：完整配置通过；逐类坏配置报错且消息含键名或原因。"""
    with temp_env("pub-t4-") as env:
        base = _full_config()  # 完整合法配置（逐例深拷贝后变异）
        config_path = env.base / "cfg.json"  # 变异配置的存放路径
        config_path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        loaded = load_release_config(env.repo, config_path=config_path)
        check("完整配置通过且返回整字典",
              isinstance(loaded, dict) and loaded["label"] == "aquilair-ontology-forge",
              str(loaded)[:80] if loaded else "None")
        import copy  # 深拷贝构造变异用例
        cases = []  # (用例名, 变异后配置, 消息必须含的关键字)
        for missing in ("label", "record", "notify", "artifacts"):
            mutated = copy.deepcopy(base)
            del mutated[missing]
            cases.append((f"缺 {missing}", mutated, missing))
        for obj_key, inner in (("record", "group_heading"), ("install", "note_template"),
                               ("notify", "identity"), ("overview", "columns")):
            mutated = copy.deepcopy(base)
            del mutated[obj_key][inner]
            cases.append((f"缺 {obj_key}.{inner}", mutated, inner))
        mutated = copy.deepcopy(base); mutated["label"] = 123; cases.append(("label 类型错误", mutated, "label"))
        mutated = copy.deepcopy(base)
        mutated["install"]["package_name_template"] = "aquilair-fde.zip"; cases.append(("包名模板缺占位符", mutated, "{version_number}"))
        mutated = copy.deepcopy(base)
        mutated["install"]["note_template"] = "<p>{version}{notes} 与 {extra}</p>"; cases.append(("note_template 多花括号", mutated, "花括号"))
        mutated = copy.deepcopy(base); mutated["overview"]["columns"] = {"version": 1, "date": 1, "summary": 4}; cases.append(("列号重复", mutated, "重复"))
        mutated = copy.deepcopy(base)
        mutated["artifacts"][1]["command"] = ["{python}", PACK_SCRIPT]; cases.append(("command 缺 {out_dir}", mutated, "{out_dir}"))
        mutated = copy.deepcopy(base); mutated["extra_top"] = 1; cases.append(("未知顶层键", mutated, "extra_top"))
        mutated = copy.deepcopy(base); mutated["install"]["extra_inner"] = 1; cases.append(("未知对象内键", mutated, "extra_inner"))
        mutated = copy.deepcopy(base); mutated["changelog_doc_url"] = "http://example.com/x"; cases.append(("地址非 https", mutated, "https://"))
        mutated = copy.deepcopy(base); mutated["label"] = "l" * 40; cases.append(("幂等键超长", mutated, "超过上限"))
        mutated = copy.deepcopy(base); mutated["notify"]["identity"] = "admin"; cases.append(("identity 非法", mutated, "identity"))
        for name, config_dict, keyword in cases:
            config_path.write_text(json.dumps(config_dict, ensure_ascii=False), encoding="utf-8")
            try:
                result = load_release_config(env.repo, config_path=config_path)
                check(f"{name}报错", False, f"未抛异常，返回 {str(result)[:60]}")
            except ReleaseConfigError as exc:
                check(f"{name}报错", keyword in str(exc), str(exc)[:160])


def case_t5(check) -> None:
    """T5 幂等键：形如 <label>-<标签>；包名模板解析。"""
    key = build_idempotency_key("aquilair-ontology-forge", "v0.6.1")
    check("幂等键形如 label-标签", key == "aquilair-ontology-forge-v0.6.1", key)
    check("包名模板解析", resolve_package_name(_full_config(), "v0.6.1") == "aquilair-fde-0.6.1.zip", "")


# ===========三、T6~T7 子进程用例==========
def case_t6(check) -> None:
    """T6 release_record --dry-run（已启用）不触发发布：无「飞书发布」字样、仓库无变化。"""
    with temp_env("pub-t6-") as env:
        _setup_full(env)
        before = _snapshot_repo(env)
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.6.1", "--note", "重复发版", "--dry-run")
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-400:]}")
        check("输出不含「飞书发布」", "飞书发布" not in out, out[-300:])
        check("仓库无变化", _snapshot_repo(env) == before, "")


def case_t7(check) -> None:
    """T7 release_publish --dry-run（真验收靶，只读）：退出 0、输出判断字样、仓库与文档版本号不变。"""
    notify = {"target_type": "chat", "target_id": "oc_ea88fe744b5407fa06e4aa08e53235a3", "identity": "bot",
              "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"}
    # T7 靶：两篇真实文档（dry-run 只读不写，永久有效；此前用的 P2 验收靶副本已按授权删除）
    real_urls = ("https://fxfl684lngi.feishu.cn/wiki/L4KKwjNgmiLl6Xkyr5ycyYqGnig",
                 "https://fxfl684lngi.feishu.cn/wiki/HMY7wsA9qiWPJRkuQYmcfKRnnxf")
    with temp_env("pub-t7-") as env:
        _setup_full(env, config=_full_config(changelog_url=real_urls[0], install_url=real_urls[1], notify=notify))
        revisions_before = tuple(feishu.read_doc(url)[0] for url in real_urls)  # 运行前文档版本号
        before = _snapshot_repo(env)
        code, out = _run_tool(env.repo, PUBLISH, "--version", "v0.6.1", "--dry-run")
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        check("输出含条目标题", "本体锻造师 v0.6.1（2026-01-02）" in out, "")
        check("输出含各工件文件名", "aquilair-ontology-forge-v0.6.1-src.zip" in out
              and "aquilair-ontology-forge-v0.6.1-diffstat.txt" in out and "aquilair-fde-0.6.1.zip" in out, "")
        check("输出含「将写入」或「已做过」", "将写入" in out or "已做过" in out, "")
        check("仓库无变化", _snapshot_repo(env) == before, "")
        revisions_after = tuple(feishu.read_doc(url)[0] for url in real_urls)  # 运行后文档版本号
        check("两份验收靶文档版本号不变", revisions_after == revisions_before,
              f"前={revisions_before} 后={revisions_after}")


# ===========四、多包用例辅助===========
# PACKAGES_CTX：多包上下文（fnb 与 xgimi 升版、mfg/launch 未升——覆盖新旧名相同分支）
PACKAGES_CTX = [
    {"name": "fnb-inventory-analyst", "version": "1.3.1", "old_version": "1.3.0",
     "new_zip": "fnb-inventory-analyst-1.3.1.zip", "old_zip": "fnb-inventory-analyst-1.3.0.zip"},
    {"name": "mfg-transfer-planner", "version": "1.3.0", "old_version": "1.3.0",
     "new_zip": "mfg-transfer-planner-1.3.0.zip", "old_zip": "mfg-transfer-planner-1.3.0.zip"},
    {"name": "launch-poc-advisor", "version": "1.3.0", "old_version": "1.3.0",
     "new_zip": "launch-poc-advisor-1.3.0.zip", "old_zip": "launch-poc-advisor-1.3.0.zip"},
    {"name": "xgimi-supply-demand-balancer", "version": "1.1.1", "old_version": "1.1.0",
     "new_zip": "xgimi-supply-demand-balancer-1.1.1.zip", "old_zip": "xgimi-supply-demand-balancer-1.1.0.zip"},
]
# COMPOSITE_NEW / COMPOSITE_OLD：与 PACKAGES_CTX 对应的新旧组合版本文本
COMPOSITE_NEW = "v1.3.1（fnb）＋ v1.3.0（mfg / launch）＋ v1.1.1（xgimi）"
COMPOSITE_OLD = "v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）"


def _multi_config() -> dict:
    """构造多包（hub 形态）合法发布配置：install 无单包专属键、packages 四包。"""
    return {
        "remotes": ["up", "mirror"], "label": "aquilair-business-hub",
        "changelog_doc_url": "https://fake.example/docx/ChangelogFake",
        "install_doc_url": "https://fake.example/docx/InstallFake",
        "record": {"group_heading": "业务应用包记录：", "title_prefix": "业务应用包"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（",
                     "row_label": "业务应用 · 四独立专家包",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "fnb-inventory-analyst",
                    "columns": {"package": 0, "version": 1, "content": 2},
                    "profile_lead": "业务应用",
                    "profile_body": "（四独立专家包）：一域一独立专家",
                    "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
                    "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
                    "current_state_prefix": "现行形态（",
                    "packages": [
                        {"manifest": "workbuddy/experts-src/fnb-inventory-analyst/plugin.json",
                         "package_name_template": "fnb-inventory-analyst-{version_number}.zip"},
                        {"manifest": "workbuddy/experts-src/mfg-transfer-planner/plugin.json",
                         "package_name_template": "mfg-transfer-planner-{version_number}.zip"},
                        {"manifest": "workbuddy/experts-src/launch-poc-advisor/plugin.json",
                         "package_name_template": "launch-poc-advisor-{version_number}.zip"},
                        {"manifest": "workbuddy/experts-src/xgimi-supply-demand-balancer/plugin.json",
                         "package_name_template": "xgimi-supply-demand-balancer-{version_number}.zip"},
                    ]},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", PACK_SCRIPT_MULTI, "--out", "{out_dir}"],
                       "manifest": "workbuddy/experts-src/fnb-inventory-analyst/plugin.json"},
                      {"type": "diffstat"}],
        "notify": {"target_type": "user", "target_id": "ou_test_placeholder", "identity": "user",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"},
    }


def _pack_script_multi(omit: str = "") -> str:
    """生成多包假打包脚本源码（按各包清单 version 产 zip；omit 指名不产该包）。

    Args:
        omit: 不产出该包名（造「缺一」场景）；空串产全部四包。
    Returns:
        脚本源码文本。
    """
    return ('"""测试用假多包打包脚本：按各包清单 version 产出安装包 zip。"""\n'
            'import argparse, json, sys\nfrom pathlib import Path\n\n\n'
            'def main() -> int:\n'
            '    parser = argparse.ArgumentParser(); parser.add_argument("--out", required=True)\n'
            '    args = parser.parse_args()\n'
            '    src = Path(__file__).resolve().parents[1] / "workbuddy" / "experts-src"\n'
            '    for pkg_dir in sorted(src.iterdir()):\n'
            '        if not pkg_dir.is_dir():\n'
            '            continue\n'
            '        manifest = json.loads((pkg_dir / "plugin.json").read_text(encoding="utf-8"))\n'
            f'        if manifest["name"] == {omit!r}:\n'
            '            continue\n'
            '        (Path(args.out) / (manifest["name"] + "-" + manifest["version"] + ".zip"))'
            '.write_bytes(b"fake multi package")\n'
            '    return 0\n\n\n'
            'if __name__ == "__main__":\n    sys.exit(main())\n')


def _install_doc(package_cell: str, version_cell: str, li_text: str,
                 state_text: str, figure_names: list) -> tuple:
    """构造多包步骤用例的主文档快照（raw_xml, tree），形态对齐实测正式文档。

    Args:
        package_cell: 清单表包名格文本（不含加粗行，模板自带）。
        version_cell: 清单表版本格文本。
        li_text: 安装步骤列表项文本。
        state_text: 现行形态段正文（日期固定 2026-01-02，与用例 ctx 的 01-03 区分）。
        figure_names: 附件卡片名列表。
    Returns:
        (raw_xml, 解析树)。
    """
    figures = "".join(f'<figure><source name="{name}"/></figure>' for name in figure_names)
    raw = ('<p id="i0">Aquilair 插件安装包</p>'
           '<table><thead><tr><th><p id="th1">安装包</p></th><th><p id="th2">版本</p></th>'
           '<th><p id="th3">内容</p></th></tr></thead><tbody><tr>'
           f'<td><p id="tp1"><b>业务应用·四独立专家包</b><br/>{package_cell}</p></td>'
           f'<td><p id="tv1">{version_cell}</p></td>'
           f'<td><p id="tc1">一域一独立专家</p></td>'
           '</tr></tbody></table>'
           f'<ol><li id="tl1">{li_text}</li></ol>'
           f'<p id="ts1"><b>现行形态（2026-01-02）</b>：{state_text}</p>'
           f'{figures}')
    return raw, ET.fromstring("<root>" + raw + "</root>")


def _multi_ctx(dry_run: bool, install_snap: tuple, packages: list | None = PACKAGES_CTX) -> dict:
    """构造多包步骤用例的同步上下文（dry_run 只做本地判断，不调飞书）。

    Args:
        dry_run: 是否只读预览。
        install_snap: 主文档快照三元组 (revision, raw_xml, tree)。
        packages: 多包上下文列表；None 模拟单包（本文件多包用例不用）。
    Returns:
        同步上下文字典。
    """
    return {
        "dry_run": dry_run, "workdir": Path(tempfile.gettempdir()), "config": _multi_config(),
        "changelog_url": "https://fake.example/docx/ChangelogFake",
        "install_url": "https://fake.example/docx/InstallFake",
        "changelog": (1, "<p id=\"x0\">占位</p>", ET.fromstring("<root><p id=\"x0\">占位</p></root>")),
        "install": install_snap,
        "label": "aquilair-business-hub", "version": "v0.6.1", "version_number": "0.6.1",
        "prev_tag": "v0.6.0", "date": "2026-01-03",
        "notes_md": "- 多包发版要点", "notes_plain": "多包发版要点",
        "artifacts": [], "package_file": None, "old_package": None, "new_package": None,
        "packages": packages,
        "package_files": {p["name"]: Path(tempfile.gettempdir()) / p["new_zip"] for p in (packages or [])},
        "composite_version": COMPOSITE_NEW, "old_composite_version": COMPOSITE_OLD,
    }


def _b1_cells(tree, install_cfg: dict) -> list:
    """按 install 配置取清单表本体行的格列表（多包用例公共定位）。"""
    return feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])


def _setup_multi_tags(env: Env, omit: str = "") -> None:
    """搭多包夹具仓：配置 + 假多包打包脚本 + 四包清单 + 双版本节，全部推两远程。

    Args:
        env: 三仓环境。omit: 传给假打包脚本的不产出包名（缺一场景）。
    """
    _write_full_config(env, _multi_config())
    _commit_file(env.repo, PACK_SCRIPT_MULTI, _pack_script_multi(omit), "chore: 多包打包脚本")
    for pkg, ver in (("fnb-inventory-analyst", "1.3.1"), ("mfg-transfer-planner", "1.3.0"),
                     ("launch-poc-advisor", "1.3.0"), ("xgimi-supply-demand-balancer", "1.1.1")):
        _commit_file(env.repo, f"workbuddy/experts-src/{pkg}/plugin.json",
                     json.dumps({"name": pkg, "version": ver}, ensure_ascii=False), "chore: 包清单")
    changelog = "## v0.6.0（2026-01-01）｜发版 tag `v0.6.0`\n- 基线版本\n"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.0")
    _git(env.repo, "tag", "v0.6.0")
    changelog = f"## v0.6.1（2026-01-02）｜发版 tag `v0.6.1`\n- 多包发版\n\n{changelog}"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.1")
    _git(env.repo, "tag", "v0.6.1")
    _git(env.repo, "push", "up", "master", "v0.6.0", "v0.6.1")
    _git(env.repo, "push", "mirror", "master", "v0.6.0", "v0.6.1")


# ===========五、T8~T11 多包用例==========
def case_t8(check) -> None:
    """T8 组合版本解析：分组、顺序（首次出现序）、全角＋、短名与版本形态断言。"""
    versions = {"fnb-inventory-analyst": "1.3.1", "mfg-transfer-planner": "1.3.0",
                "launch-poc-advisor": "1.3.0", "xgimi-supply-demand-balancer": "1.1.1"}
    order = list(versions)  # 包名顺序（fnb / mfg / launch / xgimi）
    actual = composite_version(versions, order)
    check("分组按版本聚合、组内「 / 」、组间全角＋", actual == COMPOSITE_NEW, actual)
    check("短名取包名第一个连字符前的段", "（fnb）" in actual and "（xgimi）" in actual, actual)
    actual2 = composite_version({"pkg-a": "2.0.0", "pkg-b": "1.0.0", "pkg-c": "2.0.0"},
                                ["pkg-a", "pkg-b", "pkg-c"])
    check("组序保持版本首次出现序", actual2 == "v2.0.0（pkg / pkg）＋ v1.0.0（pkg）", actual2)
    _expect_error(check, "版本带 v 前缀非法", "数字.数字.数字",
                  lambda: composite_version({"a": "v1.2.3"}, ["a"]))
    _expect_error(check, "版本为空非法", "数字.数字.数字",
                  lambda: composite_version({"a": ""}, ["a"]))
    _expect_error(check, "order 包缺版本", "数字.数字.数字",
                  lambda: composite_version({"a": "1.0.0"}, ["a", "b"]))


def case_t9(check) -> None:
    """T9 多包配置校验：合法多包通过；互斥 / 缺 manifest / 模板缺占位符 / 空数组报错。"""
    with temp_env("pub-t9-") as env:
        base = _multi_config()  # 多包合法配置（逐例深拷贝后变异）
        config_path = env.base / "cfg.json"  # 变异配置的存放路径
        config_path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        loaded = load_release_config(env.repo, config_path=config_path)
        check("多包合法配置通过且返回整字典",
              isinstance(loaded, dict) and loaded["label"] == "aquilair-business-hub",
              str(loaded)[:80] if loaded else "None")
        check("note_template 无 {version} 合法（hub 线更新说明不带版本号）",
              "{version}" not in base["install"]["note_template"] and "{notes}" in base["install"]["note_template"], "")
        import copy  # 深拷贝构造变异用例
        cases = []  # (用例名, 变异后配置, 消息必须含的关键字)
        for extra in ("package_name_template", "install_step_prefix"):
            mutated = copy.deepcopy(base)
            mutated["install"][extra] = "解压 fnb-inventory-analyst-"
            cases.append((f"packages 与 {extra} 互斥", mutated, extra))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"][0]["manifest"]
        cases.append(("packages 项缺 manifest", mutated, "manifest"))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"][1]["package_name_template"]
        cases.append(("packages 项缺模板", mutated, "package_name_template"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"][0]["package_name_template"] = "fnb-inventory-analyst.zip"
        cases.append(("packages 项模板缺占位符", mutated, "{version_number}"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"] = []
        cases.append(("packages 空数组", mutated, "非空对象数组"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"].append({"manifest": "x/plugin.json"})
        cases.append(("packages 项未知键外缺模板", mutated, "package_name_template"))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"]  # 多包 base 本无单包键：删 packages 后即「单包模式缺两键」
        cases.append(("缺 packages 且缺单包键", mutated, "install_step_prefix"))
        for name, config_dict, keyword in cases:
            config_path.write_text(json.dumps(config_dict, ensure_ascii=False), encoding="utf-8")
            try:
                result = load_release_config(env.repo, config_path=config_path)
                check(f"{name}报错", False, f"未抛异常，返回 {str(result)[:60]}")
            except ReleaseConfigError as exc:
                check(f"{name}报错", keyword in str(exc), str(exc)[:160])


def case_t10(check) -> None:
    """T10 多包步骤判断（dry-run 本地，不调飞书）：B1 包名格/版本格三态、B4、B5、B6、A3。"""
    import io
    import contextlib
    dirs = " / ".join(p["name"] for p in PACKAGES_CTX)  # 包目录名列表（文档现状形态）
    old_zips = " / ".join(p["old_zip"] for p in PACKAGES_CTX)  # 全部旧 zip 名
    new_zips = " / ".join(p["new_zip"] for p in PACKAGES_CTX)  # 全部新 zip 名
    install_cfg = _multi_config()["install"]  # install 配置（定位参数）
    #   a. B1 包名格三态
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 包名格全静态→跳过", _b1_package_cell_multi(ctx, cells, install_cfg) == "已做过将跳过", "")
    raw, tree = _install_doc(old_zips, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 包名格全旧名→将写入", _b1_package_cell_multi(ctx, cells, install_cfg) == "将写入", "")
    raw, tree = _install_doc(PACKAGES_CTX[0]["old_zip"], COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    _expect_error(check, "B1 包名格部分缺失", "文档与仓库不一致",
                  lambda: _b1_package_cell_multi(ctx, cells, install_cfg))
    #   b. B1 版本格三态
    raw, tree = _install_doc(dirs, COMPOSITE_NEW, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 版本格等于新组合→跳过", _b1_version_cell_multi(ctx, cells, install_cfg) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 版本格等于旧组合→将写入", _b1_version_cell_multi(ctx, cells, install_cfg) == "将写入", "")
    raw, tree = _install_doc(dirs, "v9.9.9（wtf）", dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    _expect_error(check, "B1 版本格其他文本报错", "文档与仓库不一致",
                  lambda: _b1_version_cell_multi(ctx, cells, install_cfg))
    #   c. B4 安装步骤：静态跳过与部分缺失（hub 步骤无版本号，预期静态跳过）
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, f"取独立专家包目录：{dirs}", "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B4 列表项静态→跳过", step_b4(ctx) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, f"解压 {PACKAGES_CTX[0]['old_zip']}", "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B4 列表项部分缺失", "文档与仓库不一致", lambda: step_b4(ctx))
    #   d. B5 现行形态段：逐包替换、已最新跳过、缺包报错
    old_names = " / ".join(f"{p['name']}-{p['old_version']}" for p in PACKAGES_CTX)
    new_names = " / ".join(f"{p['name']}-{p['version']}" for p in PACKAGES_CTX)
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs,
                             f"四独立专家包（{old_names}，解压后按 3.1 安装）", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B5 全旧名旧日期→将写入", step_b5(ctx) == "将写入", "")
    raw, tree = _install_doc(dirs, COMPOSITE_NEW, dirs,
                             f"四独立专家包（{new_names}，解压后按 3.1 安装）", [])
    raw = raw.replace("现行形态（2026-01-02）", "现行形态（2026-01-03）")
    tree = ET.fromstring("<root>" + raw + "</root>")
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B5 全新名新日期→跳过", step_b5(ctx) == "已做过将跳过", "")
    partial = " / ".join(f"{p['name']}-{p['old_version']}" for p in PACKAGES_CTX[:3])  # 缺 xgimi
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, f"四独立专家包（{partial}）", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B5 缺包报错", "文档与仓库不一致", lambda: step_b5(ctx))
    #   e. B6 附件区：逐包锚点与幂等
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [p["new_zip"] for p in PACKAGES_CTX])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B6 全部新卡已存在→跳过", step_b6(ctx) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [p["old_zip"] for p in PACKAGES_CTX])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B6 全旧卡无新卡→将写入", step_b6(ctx) == "将写入", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "",
                             [p["old_zip"] for p in PACKAGES_CTX[:3]])  # 缺 xgimi 旧卡
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B6 旧卡缺失报错", "附件卡片", lambda: step_b6(ctx))
    #   f. A3 总览表：多包版本格写组合版本（捕获 dry-run 的替换对照输出断言）
    changelog_raw = ('<h1 id="ch1">一、当前版本总览（2026-01-02）</h1>'
                     '<table><thead><tr><th><p id="ch2">插件包</p></th><th><p id="ch3">当前版本</p></th>'
                     '<th><p id="ch4">发布日</p></th><th><p id="ch5">形态</p></th>'
                     '<th><p id="ch6">内容摘要</p></th></tr></thead>'
                     '<tbody><tr><td><p id="cb0"><b>业务应用 · 四独立专家包</b></p></td>'
                     f'<td><p id="cb1">{COMPOSITE_OLD}</p></td>'
                     '<td><p id="cb2">2026-01-02</p></td>'
                     '<td><p id="cb3">一域一独立专家</p></td>'
                     '<td><p id="cb4">旧摘要</p></td></tr></tbody></table>')
    ctx = _multi_ctx(True, (1, "<p/>", ET.fromstring("<root><p id='y0'>占位</p></root>")))
    ctx["changelog"] = (1, changelog_raw, ET.fromstring("<root>" + changelog_raw + "</root>"))
    buffer = io.StringIO()  # 捕获 dry-run 打印的替换对照
    with contextlib.redirect_stdout(buffer):
        status = step_a3(ctx)
    check("A3 多包三格有变化→将写入", status == "将写入", status)
    check("A3 版本格写组合版本", COMPOSITE_NEW in buffer.getvalue(), buffer.getvalue()[-220:])


def case_t11(check) -> None:
    """T11 步骤 7 多包（子进程，不碰飞书）：缺一 zip 报错退出 1；四包齐时定位与组合版本日志正确。"""
    with temp_env("pub-t11a-") as env:  # 缺一：打包脚本不产 xgimi
        _setup_multi_tags(env, omit="xgimi-supply-demand-balancer")
        code, out = _run_tool(env.repo, PUBLISH, "--version", "v0.6.1", "--dry-run")
        check("缺一退出码为 1", code == 1, f"退出码={code}\n{out[-300:]}")
        check("报错指名缺失包 zip", "xgimi-supply-demand-balancer-1.1.1.zip" in out, out[-400:])
        check("报错步骤为定位安装包", "定位安装包" in out, "")
    with temp_env("pub-t11b-") as env:  # 四包齐：定位成功、组合版本正确（随后因假文档地址失败属预期）
        _setup_multi_tags(env)
        code, out = _run_tool(env.repo, PUBLISH, "--version", "v0.6.1", "--dry-run")
        check("四包齐时定位安装包日志出现", "====定位安装包====" in out, out[-400:])
        check("日志含全部四个新 zip 名", all(p["new_zip"] in out for p in PACKAGES_CTX), "")
        check("日志含正确组合版本", COMPOSITE_NEW in out, "")
        check("假文档地址使飞书读取失败（证明已越过定位步骤）",
              code == 1 and "飞书发布失败" in out and "定位安装包" not in out.split("====定位安装包====", 1)[1].split("====")[0],
              f"退出码={code}")


# ===========六、报告与入口==========
def main() -> int:
    """依次执行全部用例并输出中文报告。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # CASES: (用例标签, 用例函数)——函数接收 check 回调逐断言上报
    cases = [("T1 版本节解析", case_t1), ("T2 notes_plain 转换", case_t2),
             ("T3 工件产出与校验", case_t3), ("T4 配置校验", case_t4), ("T5 幂等键", case_t5),
             ("T6 release_record --dry-run 不触发发布", case_t6),
             ("T7 release_publish --dry-run 只读预览", case_t7),
             ("T8 组合版本解析", case_t8), ("T9 多包配置校验", case_t9),
             ("T10 多包步骤判断", case_t10), ("T11 步骤7多包定位", case_t11)]
    failed = False
    for label, case_fn in cases:
        print(f"\n[{label}]")
        checks: list = []

        def check(name, ok, detail=""):
            checks.append((name, ok, detail))

        try:
            case_fn(check)
        except Exception as exc:  # 用例内任何异常都构成该断言组的失败证据，不掩盖
            check("用例执行无异常", False, f"{type(exc).__name__}: {exc}")
        for name, ok, detail in checks:
            print(f"  {name}: {'PASS' if ok else 'FAIL'} ({detail})")
            failed = failed or not ok
    print()
    if failed:
        print("====发版同步飞书测试失败====")
        return 1
    print("====发版同步飞书测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
