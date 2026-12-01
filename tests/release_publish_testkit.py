"""发版同步飞书测试的共用工具（三仓环境、提交与运行辅助、断言上报原语）。

用途：承载 run_release_publish_tests 薄 runner 体系（本文件 + tests_core /
tests_multi / tests_multi_steps / tests_p4* 用例模块）共用的测试基础设施——
tools/release 导入路径注入、三仓环境（工作仓 + 上游/镜像裸远程）搭建与清理、写文件
提交、被测脚本子进程运行、ReleasePublishError 断言原语、仓库不变量快照。
用例与断言在各用例模块；本模块不含任何用例。

主要 Input：临时目录前缀（temp_env）、仓库路径与文件内容（提交辅助）、
被测脚本与参数（_run_tool）。
主要 Output：组装完成的 Env 三仓环境、HEAD SHA、子进程 (退出码, 合并输出)；
全程只在系统临时目录建仓写文件，不碰任何真实仓库。
"""

import json
import os
import subprocess
import sys
import tempfile
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入两个导入路径：
# 根路径与 tools/release 路径都要注入——release_publish*.py 内部按脚本目录惯例裸导入，
# 测试用同一裸模块名引用，保证与子进程运行时是同一套模块实例
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

from release_publish_docs import ReleasePublishError  # noqa: E402  _expect_error 断言的异常类型

# PUBLISH / RELEASE_RECORD：被测脚本路径（子进程运行对象）
PUBLISH = REPO_ROOT / "tools" / "release" / "release_publish.py"
RELEASE_RECORD = REPO_ROOT / "tools" / "release" / "release_record.py"
# PACK_SCRIPT / PACK_MANIFEST：仓库内假打包脚本与清单的相对路径（与正式配置一致）
PACK_SCRIPT = "plugins/ontology-forge/scripts/pack_workbuddy.py"
PACK_MANIFEST = "plugins/ontology-forge/.codebuddy-plugin/plugin.json"
# PACK_SCRIPT_MULTI：多包假打包脚本相对路径（hub 形态，与 hub 正式配置一致；
# 假脚本按 parents[1] 定位 workbuddy/experts-src，必须位于仓内 tools/ 层级）
PACK_SCRIPT_MULTI = "tools/pack_workbuddy.py"
# NOTE_V061：v0.6.1 默认版本节正文（多行列表，含加粗/反引号/链接各形态）
NOTE_V061 = ("- 飞书发布联调版：**新增** release_publish 三个模块\n"
             "- 支持工件上传与通知幂等\n- 修复 `dry-run` 的判断\n"
             "- 参考 [发版说明](https://example.com/notes)")


# ===========一、三仓环境搭建===========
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


def _write_full_config(env: Env, config: dict) -> None:
    """把完整配置写进仓库根并提交、同步两个远程（配置入库的真实形态）。

    Args:
        env: 三仓环境。config: 配置字典。
    """
    _commit_file(env.repo, "release-publish.json", json.dumps(config, ensure_ascii=False),
                 "chore: 启用发版同步飞书配置")
    _git(env.repo, "push", "up", "master")
    _git(env.repo, "push", "mirror", "master")


# ===========二、子进程运行与断言原语===========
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
