"""hub 多包发版同步飞书端到端自测的共用工具（环境搭建、运行与断言上报原语）。

用途：承载 run_release_publish_e2e_hub 薄 runner 体系（本文件 + e2e_hub_cases /
e2e_forge_cases / e2e_hub_p4 用例模块）共用的测试基础设施——tools/release 导入路径注入、
飞书原语与 notes_plain 复算导入、两线版本节正文常量、同步步骤名清单、工作仓库
搭建（git 三仓）、被测脚本子进程运行与 check/failed 断言上报。用例与断言在
各用例模块；本模块不含任何用例。

主要 Input：环境根目录（_make_env）、被测脚本与参数（_run_tool）。
主要 Output：工作仓库路径、(退出码, 合并输出)、断言结果（PASS/FAIL 打印与
failed 清单）。全程只在系统临时目录建仓写文件；对飞书只读写自建验收靶副本。
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径以复用飞书原语
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

import release_publish_feishu as feishu  # noqa: E402  读副本版本号/内容断言、撤回消息
from release_publish import plain_notes  # noqa: E402,F401  复算 notes_plain 供文档内容断言

# STEPS_TO_SYNC：文档同步步骤名清单（重跑时每步都应打印「已做过，跳过」；C 通知除外）
STEPS_TO_SYNC = ["A1 新条目", "A2 附件", "A3 总览表", "A4 总览标题", "B1 清单表",
                 "B2 更新说明", "B3 更新说明日期", "B4 安装步骤", "B5 现行形态段", "B6 附件区"]
# NOTE_HUB / NOTE_FORGE：两条发版的版本节正文（--note 传入，release_record 建节用）
NOTE_HUB = "- 多包 e2e：fnb 专家包升 v1.3.1（mfg / launch / xgimi 版本不变）"
NOTE_FORGE = "- 工厂线 e2e：aquilair-skill-forge v0.3.4（打包脚本随标签验证）"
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
        base: 环境根目录（父目录负责创建）。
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
