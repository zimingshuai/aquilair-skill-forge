"""远程一致性测试：release-publish.json 驱动的推送/发版自动镜像与校验。

主要 Input：tools/release/push_record.py 与 tools/release/release_record.py（sys.executable 子进程运行，
cwd=repo，传 --repo .）；tools/release/release_config.py 与 tools/release/remote_sync.py（函数级导入）；
每个用例在系统临时目录自建三仓环境——工作仓库 repo + 裸仓库 up.git/mirror.git，
远程名 up（上游）与 mirror（镜像）。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====远程一致性测试通过/失败==== 定界）；
进程退出码全过为 0、任一 FAIL 为 1。全程只在系统临时目录建仓写文件，不碰任何真实仓库。
"""

import json
import os
import subprocess
import sys
import tempfile
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入导入路径以引用被测模块
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tools.release.release_config import RELEASE_CONFIG_FILENAME, ReleaseConfigError, load_release_config
from tools.release.remote_sync import verify_consistency

# PUSH_RECORD / RELEASE_RECORD：被测脚本路径（子进程运行对象）
PUSH_RECORD = REPO_ROOT / "tools" / "release" / "push_record.py"
RELEASE_RECORD = REPO_ROOT / "tools" / "release" / "release_record.py"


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
        AssertionError: check=True 且命令失败时抛出（带 stderr，环境问题即 FAIL）。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败：{(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


# Env：一个用例的三仓环境——base 环境根目录（临时目录）、repo 工作仓库、
# up 上游裸仓库（远程名 up）、mirror 镜像裸仓库（远程名 mirror）
Env = namedtuple("Env", "base repo up mirror")


def _make_env(base: Path) -> Env:
    """在给定目录下建三仓并完成初始提交与双远程同步。

    Args:
        base: 环境根目录（已存在）。
    Returns:
        组装好的 Env。
    """
    env = Env(base, base / "repo", base / "up.git", base / "mirror.git")
    #   1. 建工作仓库与两个裸仓库，设测试身份与行尾（分支固定 master）
    for init_args in (["init", "-b", "master", "repo"],
                      ["init", "--bare", "up.git"], ["init", "--bare", "mirror.git"]):
        _git(base, *init_args)
    for cfg_args in (["config", "user.name", "forge-test"], ["config", "user.email", "forge-test@example.com"],
                     ["config", "core.autocrlf", "false"]):
        _git(env.repo, *cfg_args)
    #   2. 挂远程（本地裸仓库路径），写初始提交并推送——up 建立跟踪，mirror 同步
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
        repo: 工作仓库路径。
        filename: 相对仓库根的文件名。
        content: 文件内容。
        message: 提交说明。
    Returns:
        HEAD 完整 SHA。
    """
    (repo / filename).write_text(content, encoding="utf-8", newline="")
    _git(repo, "add", filename)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _enable_config(env: Env) -> None:
    """在仓库根写 release-publish.json 并提交、同步到 up 与 mirror（配置入库的真实形态）。

    Args:
        env: 三仓环境。
    """
    (env.repo / RELEASE_CONFIG_FILENAME).write_text(json.dumps({"remotes": ["up", "mirror"]}), encoding="utf-8")
    _git(env.repo, "add", RELEASE_CONFIG_FILENAME)
    _git(env.repo, "commit", "-m", "chore: 启用远程一致性配置")
    _git(env.repo, "push", "up", "master")
    _git(env.repo, "push", "mirror", "master")


def _run_tool(repo: Path, script: Path, *args: str) -> tuple:
    """以子进程运行被测脚本（cwd=repo，--repo .），返回 (退出码, 合并输出)。

    Args:
        repo: 工作仓库路径（子进程 cwd）。
        script: 被测脚本路径。
        *args: 附加命令行参数。
    Returns:
        (退出码, stdout+stderr 合并文本)。
    """
    # PYTHONIOENCODING：强制子进程 stdio 用 utf-8，避免 Windows 控制台编码乱码
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, str(script), "--repo", ".", *args], cwd=str(repo),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=120)
    return result.returncode, result.stdout + "\n" + result.stderr


# _sha：读引用的完整 SHA（--verify 保证不存在时 check=False 返回空串，供跨仓比对）
_sha = lambda repo, ref, check=True: _git(repo, "rev-parse", "--verify", ref, check=check)


def _release_rejected(check, env: Env, version: str, keywords: tuple) -> str:
    """真跑与 --dry-run 各发一次版，断言两次都被预检拒绝且输出含全部关键字。

    Args:
        check: 断言上报回调。
        env: 三仓环境。
        version: 发版版本号（形如 v1.0.0）。
        keywords: 拒绝输出必须同时包含的关键字元组。
    Returns:
        --dry-run 那次的合并输出（供调用方做补充断言）。
    """
    out_last = ""
    for argv in ((), ("--dry-run",)):
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", version, "--note", "测试发版", *argv)
        mode = "真跑" if not argv else "--dry-run"
        check(f"{mode}退出码为 1", code == 1, f"退出码={code}\n{out[-600:]}")
        check(f"{mode}输出含 {'与'.join(keywords)}",
              "====拒绝发版====" in out and all(k in out for k in keywords), out[-400:])
        out_last = out
    return out_last


def _assert_no_release_side_effects(check, env: Env, version: str, head_before: str) -> None:
    """断言发版被拒绝后无副作用：无新版本标签、无版本节、HEAD 未变。

    Args:
        check: 断言上报回调。
        env: 三仓环境。
        version: 尝试发版的版本号（断言本地没有打这个标签）。
        head_before: 发版尝试前的 HEAD 完整 SHA。
    """
    check("本地没有新版本标签", not _git(env.repo, "tag", "--list", version), "")
    check("CHANGELOG 没有版本节", not (env.repo / "CHANGELOG.md").exists(), "")
    check("HEAD 没有变", _sha(env.repo, "refs/heads/master") == head_before, "")


# ===========二、push_record 用例（T1~T5、T11）==========
def case_t1(check) -> None:
    """T1 未启用·正常推送：行为与改动前等价，mirror 不被波及。"""
    with temp_env("sync-t1-") as env:
        initial_head = _sha(env.repo, "refs/heads/master")
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        code, out = _run_tool(env.repo, PUSH_RECORD)
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        check("输出含 ====推送完成====", "====推送完成====" in out, "")
        changelog = (env.repo / "CHANGELOG.md").read_text(encoding="utf-8")
        check("CHANGELOG 生成制度头", "# 推送记录（CHANGELOG）" in changelog, "")
        check("CHANGELOG 生成记录节", "## push/" in changelog, "")
        new_tags = _git(env.repo, "tag", "--list", "push/*").split()
        check("新锚点标签存在", bool(new_tags), f"push/*={new_tags}")
        mirror_head = _sha(env.mirror, "refs/heads/master")
        check("mirror 未被更新", mirror_head == initial_head, f"初始={initial_head[:12]}")


def case_t2(check) -> None:
    """T2 未启用·没有未推送提交：保持原拒绝文案与退出码 1。"""
    with temp_env("sync-t2-") as env:
        code, out = _run_tool(env.repo, PUSH_RECORD)
        check("退出码为 1", code == 1, f"退出码={code}")
        check("输出含原拒绝文案", "没有未推送的提交，无需记录" in out, out[-300:])


def case_t3(check) -> None:
    """T3 已启用·正常推送自动镜像：不带 --also，mirror 分支与新标签都同步。"""
    with temp_env("sync-t3-") as env:
        _enable_config(env)
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        code, out = _run_tool(env.repo, PUSH_RECORD)
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        check("mirror 分支与本地一致",
              _sha(env.mirror, "refs/heads/master") == _sha(env.repo, "refs/heads/master"), "")
        new_tags = _git(env.repo, "tag", "--list", "push/*").split()
        check("本地产生一个新标签", len(new_tags) == 1, f"push/*={new_tags}")
        tag_name = new_tags[0]
        check("mirror 新标签与本地一致",
              _sha(env.mirror, f"refs/tags/{tag_name}") == _sha(env.repo, f"refs/tags/{tag_name}"), f"标签={tag_name}")


def case_t4(check) -> None:
    """T4 已启用·仅补镜像：无未推送提交时补齐落后 mirror，不写记录不建标签。"""
    with temp_env("sync-t4-") as env:
        _enable_config(env)
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        _git(env.repo, "tag", "anchor-a")
        _git(env.repo, "push", "up", "master", "anchor-a")
        _git(env.repo, "push", "mirror", "master", "anchor-a")
        _commit_file(env.repo, "b.txt", "B\n", "feat: 变更二")
        #   造落后：新提交只推 up；再删掉 mirror 上已有的标签
        _git(env.repo, "push", "up", "master")
        _git(env.mirror, "update-ref", "-d", "refs/tags/anchor-a")
        code, out = _run_tool(env.repo, PUSH_RECORD)
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-600:]}")
        check("输出含 ====仅补镜像====", "====仅补镜像====" in out, "")
        check("mirror 分支恢复一致", _sha(env.mirror, "refs/heads/master") == _sha(env.repo, "refs/heads/master"), "")
        check("mirror 标签恢复一致", _sha(env.mirror, "refs/tags/anchor-a") == _sha(env.repo, "refs/tags/anchor-a"), "")
        check("没有产生新标签", not _git(env.repo, "tag", "--list", "push/*"), "")
        check("没有写 CHANGELOG", not (env.repo / "CHANGELOG.md").exists(), "")


def case_t5(check) -> None:
    """T5 已启用·分叉拒绝：mirror 指向本地不存在的提交时拒绝同步且不动它。"""
    with temp_env("sync-t5-") as env:
        _enable_config(env)
        #   在 mirror 上造本地不存在的分叉提交（无父提交，指向同一棵树，强制指到 mirror 分支）
        diverged_sha = _git(env.repo, "commit-tree", _git(env.repo, "rev-parse", "master^{tree}"), "-m", "分叉提交")
        _git(env.repo, "push", "-f", "mirror", f"{diverged_sha}:refs/heads/master")
        code, out = _run_tool(env.repo, PUSH_RECORD)
        check("退出码为 1", code == 1, f"退出码={code}\n{out[-600:]}")
        check("输出含 ====拒绝同步====", "====拒绝同步====" in out, "")
        check("mirror 分支未被改动", _sha(env.mirror, "refs/heads/master") == diverged_sha, "")


def case_t11(check) -> None:
    """T11 未启用·镜像失败如实上报：--also 指向不可达 mirror 时退出 1。"""
    with temp_env("sync-t11-") as env:
        #   把 mirror 地址改成不存在的路径（远程名仍在，--also 校验可通过）
        _git(env.repo, "remote", "set-url", "mirror", str(env.base / "gone-mirror.git"))
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        code, out = _run_tool(env.repo, PUSH_RECORD, "--also", "mirror")
        check("退出码为 1", code == 1, f"退出码={code}\n{out[-500:]}")
        check("输出含 ====镜像失败====", "====镜像失败====" in out, "")
        check("输出含 git 报错关键字（坏地址路径）", "gone-mirror.git" in out, "")
        check("上游 up 已正常推送", _sha(env.up, "refs/heads/master") == _sha(env.repo, "refs/heads/master"), "")


# ===========三、release_record 用例（T6~T8）==========
def case_t6(check) -> None:
    """T6 已启用·发版预检拦截：mirror 缺标签（落后）时真跑与 --dry-run 都被拒绝。"""
    with temp_env("sync-t6-") as env:
        _enable_config(env)
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        _git(env.repo, "tag", "anchor-a")
        _git(env.repo, "push", "up", "master", "anchor-a")
        #   造落后：mirror 只同步分支，缺 anchor-a 标签——预检必须拦下
        _git(env.repo, "push", "mirror", "master")
        _release_rejected(check, env, "v1.0.0", ("====拒绝发版====",))
        _assert_no_release_side_effects(check, env, "v1.0.0", _sha(env.repo, "refs/heads/master"))


def case_t7(check) -> None:
    """T7 已启用·发版正常：新标签在 up 与 mirror 上都等于本地。"""
    with temp_env("sync-t7-") as env:
        _enable_config(env)
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", "v1.0.0", "--note", "正式发版")
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-600:]}")
        local_tag = _sha(env.repo, "refs/tags/v1.0.0")
        check("up 上新标签等于本地", _sha(env.up, "refs/tags/v1.0.0") == local_tag, "")
        check("mirror 上新标签等于本地", _sha(env.mirror, "refs/tags/v1.0.0") == local_tag, "")
        changelog = (env.repo / "CHANGELOG.md").read_text(encoding="utf-8")
        check("CHANGELOG 有版本节", "## v1.0.0（" in changelog, "")


def case_t8(check) -> None:
    """T8 预检通过后推送阶段失败与恢复：pre-receive 拒推如实上报，删钩子重跑补齐。"""
    with temp_env("sync-t8-") as env:
        _enable_config(env)
        #   先真发一版，保证本地已有标签在各远程一致（预检可通过的前置状态）
        _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.1.0", "--note", "首发")
        #   第一段：mirror 放服务端 pre-receive 钩子——ls-remote 仍可达（预检通过），推送被拒
        hook = env.mirror / "hooks" / "pre-receive"
        hook.write_text('#!/bin/sh\necho "rejected by pre-receive" >&2\nexit 1\n', encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.2.0", "--note", "二次发版")
        check("退出码为 1", code == 1, f"退出码={code}\n{out[-600:]}")
        check("输出含 ====tag推送失败====", "====tag推送失败====" in out, "")
        local_tag = _sha(env.repo, "refs/tags/v0.2.0")
        check("up 上新标签等于本地", _sha(env.up, "refs/tags/v0.2.0") == local_tag, "")
        check("mirror 上没有该标签", not _sha(env.mirror, "refs/tags/v0.2.0", check=False), "")
        check("本地有该标签", bool(local_tag), "")
        check("本地有版本节", "## v0.2.0（" in (env.repo / "CHANGELOG.md").read_text(encoding="utf-8"), "")
        #   第二段：删掉钩子重跑同一条发版命令——本次标签不参与预检，幂等补推成功
        head_before = _sha(env.repo, "refs/heads/master")
        hook.unlink()
        code2, out2 = _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.2.0", "--note", "二次发版")
        check("重跑退出码为 0", code2 == 0, f"退出码={code2}\n{out2[-600:]}")
        check("重跑输出含 ====发版完成====", "====发版完成====" in out2, "")
        check("重跑后 mirror 标签等于本地", _sha(env.mirror, "refs/tags/v0.2.0") == local_tag, "")
        check("重跑后 up 标签仍等于本地", _sha(env.up, "refs/tags/v0.2.0") == local_tag, "")
        check("重跑没有新增提交（HEAD 不变）", _sha(env.repo, "refs/heads/master") == head_before, "")


def case_t12(check) -> None:
    """T12 镜像分支落后于上游：up 在第二个提交、mirror 在第一个，发版必须拒绝。"""
    with temp_env("sync-t12-") as env:
        _enable_config(env)  # 第一个提交（配置 commit）已同步 up 与 mirror
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")  # 第二个提交
        #   up 推到第二个提交，mirror 停在第一个提交，HEAD 为第二个提交，无标签
        _git(env.repo, "push", "up", "master")
        head_before = _sha(env.repo, "refs/heads/master")
        out = _release_rejected(check, env, "v1.0.0", ("mirror", "落后"))
        #   三态标注：up 领先（其提交不是别人的祖先，别人是它的祖先）、mirror 落后
        up_line = next((line for line in out.splitlines() if "up @" in line), "")
        check("up @ 所在行标注「（领先）」", "（领先）" in up_line, up_line)
        check("输出不含 up @ 加「（已分叉）」", not any("up @" in line and "（已分叉）" in line for line in out.splitlines()), "")
        _assert_no_release_side_effects(check, env, "v1.0.0", head_before)


def case_t13(check) -> None:
    """T13 镜像不可达时发版：预检必须拒绝，不建版本节、不打标签。"""
    with temp_env("sync-t13-") as env:
        _enable_config(env)
        #   mirror 地址指向不存在的路径（远程不可达），up 保持正常
        _git(env.repo, "remote", "set-url", "mirror", str(env.base / "gone-mirror.git"))
        head_before = _sha(env.repo, "refs/heads/master")
        _release_rejected(check, env, "v1.0.0", ("无法访问",))
        _assert_no_release_side_effects(check, env, "v1.0.0", head_before)
        check("up 上没有新标签", not _sha(env.up, "refs/tags/v1.0.0", check=False), "")


def case_t14(check) -> None:
    """T14 排除范围只有本次标签：mirror 缺与本次发版无关的旧标签时发版仍被拒绝。"""
    with temp_env("sync-t14-") as env:
        _enable_config(env)
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        _git(env.repo, "tag", "old-anchor")
        _git(env.repo, "push", "up", "master", "old-anchor")
        #   mirror 只同步分支，缺与本次发版无关的旧标签 old-anchor——预检必须拦截
        _git(env.repo, "push", "mirror", "master")
        head_before = _sha(env.repo, "refs/heads/master")
        _release_rejected(check, env, "v1.1.0", ("old-anchor",))
        _assert_no_release_side_effects(check, env, "v1.1.0", head_before)


def case_t15(check) -> None:
    """T15 CHANGELOG 由发版首次创建后重跑：版本节位于文件首行不漏判，只补推送。"""
    with temp_env("sync-t15-") as env:
        _enable_config(env)  # 仓库内无 CHANGELOG.md——搭建步骤不会生成它
        _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.2.0", "--note", "首发")
        #   在 mirror 裸仓库删掉该标签，造"远程丢标签、重跑只补推送"场景
        _git(env.mirror, "update-ref", "-d", "refs/tags/v0.2.0")
        head_before = _sha(env.repo, "refs/heads/master")
        commit_count = len(_git(env.repo, "rev-list", "HEAD").split())
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.2.0", "--note", "首发")
        check("重跑退出码为 0", code == 0, f"退出码={code}\n{out[-600:]}")
        check("输出含「版本节：已存在」", "版本节：已存在" in out, out[-300:])
        check("本地提交数不变", len(_git(env.repo, "rev-list", "HEAD").split()) == commit_count, "")
        check("HEAD 不变", _sha(env.repo, "refs/heads/master") == head_before, "")
        changelog_lines = (env.repo / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
        section = [line for line in changelog_lines if line.startswith("## v0.2.0（")]
        check("版本节行恰好 1 个", len(section) == 1, f"{section}")
        check("本地标签指向 HEAD", _sha(env.repo, "refs/tags/v0.2.0") == head_before, "")
        check("mirror 标签等于本地", _sha(env.mirror, "refs/tags/v0.2.0") == _sha(env.repo, "refs/tags/v0.2.0"), "")


# ===========四、函数级用例（T9~T10）==========
def case_t9(check) -> None:
    """T9 verify_consistency：识别缺失标签、同名标签指向不同、分支落后，一致时为空。"""
    with temp_env("sync-t9-") as env:
        _commit_file(env.repo, "a.txt", "A\n", "feat: 变更一")
        _git(env.repo, "tag", "moved-tag")
        _git(env.repo, "push", "up", "master", "moved-tag")
        #   1. 制造三种不一致：缺失标签（不推）、同名标签指向不同（本地重打）、分支落后（不推）
        _commit_file(env.repo, "b.txt", "B\n", "feat: 变更二")
        _git(env.repo, "tag", "missing-tag")
        _git(env.repo, "tag", "-f", "moved-tag")
        problems = verify_consistency(env.repo, ["up"], "master", ["missing-tag", "moved-tag"])
        check("报出 3 条不一致", len(problems) == 3, f"{problems}")
        check("识别远程缺失标签", any("missing-tag" in p and "远程缺失" in p for p in problems), "")
        check("识别同名标签指向不同", any("moved-tag" in p and "指向不同" in p for p in problems), "")
        check("识别分支落后", any("master" in p and "指向" in p for p in problems), "")
        #   2. 全部同步后必须返回空列表
        _git(env.repo, "push", "up", "master", "missing-tag")
        _git(env.repo, "push", "-f", "up", "refs/tags/moved-tag")
        check("全部一致时返回空列表",
              verify_consistency(env.repo, ["up"], "master", ["missing-tag", "moved-tag"]) == [], "")


def case_t10(check) -> None:
    """T10 配置校验：各类坏配置抛 ReleaseConfigError 且消息含关键字；缺文件返回 None。"""
    with temp_env("sync-t10-") as env:
        # bad_cases: (用例名, 配置 JSON 文本, 消息必须含的关键字)
        bad_cases = [
            ("缺 remotes", "{}", "remotes"), ("空数组", '{"remotes": []}', "空数组"),
            ("含重复", '{"remotes": ["up", "up"]}', "重复"), ("含非字符串", '{"remotes": ["up", 123]}', "非字符串"),
            ("未知顶层键", '{"remotes": ["up"], "extra": true}', "extra"), ("远程名不存在", '{"remotes": ["ghost", "up"]}', "ghost"),
            ("遗漏上游远程", '{"remotes": ["mirror"]}', "遗漏上游"),
        ]
        for name, text, keyword in bad_cases:
            path = env.base / f"cfg-{keyword or name}.json"
            path.write_text(text, encoding="utf-8")
            try:
                result = load_release_config(env.repo, config_path=path)
                check(f"{name}抛 ReleaseConfigError", False, f"未抛异常，返回 {result}")
            except ReleaseConfigError as exc:
                check(f"{name}抛 ReleaseConfigError", keyword in str(exc), str(exc))
        result = load_release_config(env.repo)
        check("配置文件不存在返回 None", result is None, f"返回 {result}")


# ===========五、报告与入口==========
def main() -> int:
    """依次执行全部用例并输出中文报告。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # CASES: (用例标签, 用例函数)——函数接收 check 回调逐断言上报
    cases = [
        ("T1 未启用·正常推送", case_t1),
        ("T2 未启用·没有未推送提交", case_t2),
        ("T3 已启用·正常推送自动镜像", case_t3),
        ("T4 已启用·仅补镜像", case_t4),
        ("T5 已启用·分叉拒绝", case_t5),
        ("T6 已启用·发版预检拦截", case_t6),
        ("T7 已启用·发版正常", case_t7),
        ("T8 预检通过后推送阶段失败", case_t8),
        ("T9 verify_consistency 函数断言", case_t9),
        ("T10 配置校验函数断言", case_t10),
        ("T11 未启用·镜像失败如实上报", case_t11),
        ("T12 镜像分支落后于上游", case_t12),
        ("T13 镜像不可达时发版", case_t13),
        ("T14 排除范围只有本次标签", case_t14),
        ("T15 CHANGELOG 由发版首次创建后重跑", case_t15),
    ]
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
        print("====远程一致性测试失败====")
        return 1
    print("====远程一致性测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
