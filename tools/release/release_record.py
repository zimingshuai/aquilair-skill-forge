"""发版记录工具（与 push_record 分离：push 是 push，发布是发布）。

用途：执行一次完整发版动作——CHANGELOG 版本节 → 发版 tag（v* 前缀，不可变
锚点）→ 推送发版 tag 到分支上游远程（可选 --also 镜像远程同步）。推送记录
走 push_record.py，本工具不碰 push/* tag、不推分支提交，两个动作完全解耦。

主要 Input：--repo 目标仓库路径（必填）、--version 发版版本号 vX.Y.Z（必填）、
--note 发版要点（首次建节时必填）、--also 镜像远程名列表（可选）、--dry-run
只预览不执行（可选）。
主要 Output：CHANGELOG.md 版本节 + 本地/远程 v* tag；控制台输出中文执行日志。
幂等：版本节已存在则跳过建节，tag 已存在且指向一致则只补推送——支持重入补推。
远程一致性：仓库根放 release-publish.json（见 release_config.py）即启用——
发版前预检配置的全部远程（远程之间分支不一致、与本地分叉、任一远程无法
访问、本地已有标签在各远程不一致即拒绝——本次正在发版的标签除外，先跑
push_record 补齐），预检通过才建版本节打标签；推完以远程实际引用校验版本
tag 一致。
飞书联动：配置为完整形态（见 release_config.py）时，标签在全部远程一致后自动
调用同目录 release_publish.py 把本次发版同步到飞书；发布失败不回滚发版，返回 1
并给出重跑命令。
"""

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from release_config import load_release_config
from remote_sync import (
    RemoteSyncError,
    is_ancestor,
    local_sha,
    mirror_remotes,
    remote_refs,
    verify_consistency,
)

# PUSH_RECORD_PATH：push_record.py 完整路径——预检拒绝时给人工的补齐命令用
PUSH_RECORD_PATH = Path(__file__).resolve().parent / "push_record.py"
# RELEASE_PUBLISH_PATH：release_publish.py 完整路径——发版成功后联动飞书发布用
RELEASE_PUBLISH_PATH = Path(__file__).resolve().parent / "release_publish.py"


# ===========一、Git 操作封装==========
def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出。

    Args:
        repo: 目标仓库根目录路径。
        *args: git 子命令及其参数。
        check: 为 False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出；check=False 且失败时返回空串。
    Raises:
        subprocess.CalledProcessError: check=True 且命令返回非零时抛出。
    """
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, "git " + " ".join(args), result.stderr
        )
    return result.stdout.strip()


def _upstream_remote(repo: Path) -> str:
    """取分支上游远程名（@{u} 形如 gitlab/master，取斜杠前段）。

    Args:
        repo: 目标仓库根目录路径。
    Returns:
        远程名字符串。
    Raises:
        subprocess.CalledProcessError: 分支无上游跟踪时抛出。
    """
    upstream = _git(repo, "rev-parse", "--abbrev-ref",
                    "--symbolic-full-name", "@{u}")
    return upstream.split("/", 1)[0]


# ===========二、版本节与发版校验==========
def _version_section_exists(repo: Path, version: str) -> bool:
    """判断 CHANGELOG.md 中是否已有该版本的发版节。

    按行首判断（版本号为字面量前缀比较，不做正则解释）：版本节可能位于
    文件首行——仓库原本没有 CHANGELOG.md、由发版工具首次创建时版本节前
    面没有换行，按「\\n## version（」子串匹配会漏判，故逐行检查行首。

    Args:
        repo: 目标仓库根目录路径。
        version: 版本号（如 v0.3.0）。
    Returns:
        存在某一行以「## {version}（」开头返回 True；文件不存在或未建节返回 False。
    """
    changelog = repo / "CHANGELOG.md"
    if not changelog.exists():
        return False
    #   行首前缀字面量比较——首行版本节（前面无换行）同样能命中
    section_prefix = f"## {version}（"
    return any(line.startswith(section_prefix)
               for line in changelog.read_text(encoding="utf-8").splitlines())


def _append_version_section(repo: Path, version: str, note: str) -> None:
    """把发版版本节插入 CHANGELOG 顶部（倒序，与 push_record 制度头兼容）。

    Args:
        repo: 目标仓库根目录路径。
        version: 版本号（如 v0.3.0）。
        note: 发版要点（记入节内）。
    Returns:
        None。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    section = f"## {version}（{today}）｜发版 tag `{version}`\n{note}\n"
    changelog = repo / "CHANGELOG.md"
    old = changelog.read_text(encoding="utf-8") if changelog.exists() else ""
    idx = old.find("\n## ")
    insert_at = idx + 1 if idx != -1 else len(old.rstrip()) + 1
    changelog.write_text(old[:insert_at] + section + "\n" + old[insert_at:],
                         encoding="utf-8", newline="")


def _tag_state(repo: Path, version: str, remote: str) -> tuple:
    """核对发版 tag 的本地与远程状态。

    Args:
        repo: 目标仓库根目录路径。
        version: 版本号（如 v0.3.0）。
        remote: 上游远程名。
    Returns:
        (本地是否存在, 本地指向短哈希或空, 远程是否已有该 tag)。
    """
    #   --verify 必加：rev-parse 对不存在的 ref 会回显原文且可能 exit 0（实测坑），加它才保证「不存在=空」
    local_sha = _git(repo, "rev-parse", "--verify", f"{version}^{{commit}}", check=False)[:12]
    has_local = bool(local_sha)
    remote_refs = _git(repo, "ls-remote", "--tags", remote, version, check=False)
    has_remote = f"refs/tags/{version}" in remote_refs
    return has_local, local_sha, has_remote


def _precheck_remotes(repo: Path, config: dict, current_tag: str) -> int:
    """发版前预检：远程互相一致、与本地一致、已有标签一致，全部通过才允许建节打标签。

    判定顺序（不可调换）：① 逐远程读取分支引用，任一远程无法访问即拒绝；
    ② 任一远程缺分支即拒绝；③ 全部配置远程的分支 SHA 必须完全相同（不同则
    逐远程标注「落后/领先/已分叉」并拒绝）；④ 共同分支 SHA 必须等于本地 HEAD
    或是其祖先；⑤ 本地除本次发版标签外的全部标签在每个远程都存在且指向一致
    （本次标签在远程的缺失正是这次发版要修复的，不参与检查，由发版原有逻辑
    处理——本地已存在且不指向 HEAD 按版本号复用拒绝，存在且指向 HEAD 只补推送）。
    预检在建版本节、打标签之前完成，--dry-run 同样执行。

    Args:
        repo: 目标仓库根目录路径。
        config: 发布配置 {"remotes": [...]}。
        current_tag: 本次发版的版本标签名（形如 v0.2.0），不参与第⑤步检查。
    Returns:
        0 预检通过；1 预检失败（已打印拒绝信息，未产生任何本地变更）。
    Raises:
        RemoteSyncError: 分支读取通过后、标签读取阶段远程突然不可达时抛出（报错退出）。
    """
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    head_sha = _git(repo, "rev-parse", "HEAD")
    #   本地已有标签（排除本次发版标签——它的远程缺失正是发版要修复的，不参与预检）
    all_tags = [t for t in _git(repo, "tag", "--list").split() if t != current_tag]
    #   1. 逐远程读取分支引用——任一不可达即拒绝，不放行、不继续
    branch_shas = {}  # 远程名 → 其分支指向的完整 SHA
    for remote in config["remotes"]:
        try:
            refs_map = remote_refs(repo, remote, [f"refs/heads/{branch}"])
        except RemoteSyncError as exc:
            print(f"====拒绝发版====: 远程 {remote} 无法访问（{exc}）"
                  f"——无法确认远程一致，本次未建版本节、未打标签", file=sys.stderr)
            return 1
        remote_branch_sha = refs_map.get(f"refs/heads/{branch}")
        if remote_branch_sha is None:
            print(f"====拒绝发版====: 远程 {remote} 缺少分支 {branch}"
                  f"；先同步：python {PUSH_RECORD_PATH} --repo {repo}", file=sys.stderr)
            return 1
        branch_shas[remote] = remote_branch_sha
    #   2. 全部配置远程的分支 SHA 必须完全相同（GitHub 落后 GitLab 也算不一致）
    distinct_shas = set(branch_shas.values())
    if len(distinct_shas) > 1:
        parts = []  # 每个远程的短哈希与状态标注（落后 / 领先 / 已分叉）
        for remote, sha in branch_shas.items():
            others = [o for o in distinct_shas if o != sha]
            #   落后：它是某个其他远程所指向提交的祖先
            lagged = any(is_ancestor(repo, sha, other) for other in others)
            #   领先：它不落后，且某个其他远程所指向提交是它的祖先
            ahead = (not lagged) and any(is_ancestor(repo, other, sha) for other in others)
            #   其余情况（互不为祖先，或提交对象在本地不存在）= 已分叉
            status = "落后" if lagged else ("领先" if ahead else "已分叉")
            parts.append(f"远程 {remote} @ {sha[:12]}（{status}）")
        print(f"====拒绝发版====: 远程分支不一致——{'、'.join(parts)}"
              f"；先同步：python {PUSH_RECORD_PATH} --repo {repo}", file=sys.stderr)
        return 1
    common_sha = distinct_shas.pop()
    #   3. 共同分支 SHA 必须等于本地 HEAD 或是其祖先
    if not is_ancestor(repo, common_sha, head_sha):
        print(f"====拒绝发版====: 远程分支不是本地 HEAD 的祖先（本地落后于远程，或两边已分叉）"
              f"——远程共同指向 {common_sha[:12]}，本地 HEAD {head_sha[:12]}"
              f"；先同步：python {PUSH_RECORD_PATH} --repo {repo}", file=sys.stderr)
        return 1
    #   4. 本地全部标签在每个远程都必须存在且指向一致
    local_tag_shas = {t: local_sha(repo, f"refs/tags/{t}") for t in all_tags}
    for remote in config["remotes"]:
        refs_map = remote_refs(repo, remote,
                               [f"refs/tags/{t}" for t in all_tags]) if all_tags else {}
        for tag_name in all_tags:
            remote_tag_sha = refs_map.get(f"refs/tags/{tag_name}")
            if remote_tag_sha is None:
                print(f"====拒绝发版====: 远程 {remote} 与本地不一致——"
                      f"标签 {tag_name} 远程缺失（本地 {local_tag_shas[tag_name][:12]}）"
                      f"；先同步：python {PUSH_RECORD_PATH} --repo {repo}", file=sys.stderr)
                return 1
            if remote_tag_sha != local_tag_shas[tag_name]:
                print(f"====拒绝发版====: 远程 {remote} 与本地不一致——"
                      f"标签 {tag_name} 指向 {remote_tag_sha[:12]}，本地为 {local_tag_shas[tag_name][:12]}（指向不同）"
                      f"；先同步：python {PUSH_RECORD_PATH} --repo {repo}", file=sys.stderr)
                return 1
    return 0


# ===========三、主流程（发布动作）==========
def release(repo: Path, version: str, note: str, also: list, dry_run: bool,
            config: dict | None = None) -> int:
    """执行发版主流程：建版本节（幂等）→ 打 v tag（冲突拒绝）→ 推 tag 到远程。

    Args:
        repo: 目标仓库根目录路径。
        version: 版本号（形如 v0.3.0 或 0.3.0，内部统一加 v 前缀）。
        note: 发版要点；版本节不存在时必填。
        also: 镜像远程名列表（可为空）；已启用配置时为「配置镜像 ∪ --also」合并结果。
        dry_run: True 时只打印将执行的动作，不产生任何变更。
        config: 发布配置 {"remotes": [...]}；None 表示仓库未启用远程一致性。
    Returns:
        进程退出码：0 成功；1 校验失败或执行失败。
    """
    #   1. 归一版本号（容错裸版本号），校验已 commit（发版不打未提交内容）
    version = version if version.startswith("v") else "v" + version
    if _git(repo, "status", "--porcelain", check=False):
        print("====拒绝发版====: 工作区有未提交变更——先 commit 再发版", file=sys.stderr)
        return 1
    remote = _upstream_remote(repo)
    #   已启用：合并镜像远程 + 发版前预检（dry-run 也必须执行并暴露问题）
    if config is not None:
        also = mirror_remotes(repo, config["remotes"], also)
        if _precheck_remotes(repo, config, version) != 0:
            return 1
    has_local, local_ref, has_remote = _tag_state(repo, version, remote)
    #   安全校验先行（dry-run 也必须暴露）：本地 tag 已存在且不指向 HEAD = 版本号复用
    if has_local:
        head_sha = _git(repo, "rev-parse", "HEAD")[:12]
        if local_ref != head_sha:
            print(f"====拒绝发版====: {version} 已指向 {local_ref} 而非 HEAD {head_sha}"
                  f"（版本号不可变，不得复用）", file=sys.stderr)
            return 1
    need_section = not _version_section_exists(repo, version)
    if need_section and not note:
        print(f"====拒绝发版====: {version} 无版本节且未提供 --note 要点", file=sys.stderr)
        return 1
    print(f"====发版计划====: {repo.name} {version} → {remote}"
          + (f" + 镜像 {','.join(also)}" if also else ""))
    print(f"  版本节：{'新建' if need_section else '已存在（跳过建节，补推场景）'}｜"
          f"tag：{'新建' if not has_local else f'已存在@{local_ref}'}｜"
          f"远程：{'已有' if has_remote else '待推'}")
    if dry_run:
        print("====预览结束====: --dry-run 未执行任何变更")
        return 0
    #   2. 建版本节并提交（已有节则跳过——幂等重入）
    if need_section:
        _append_version_section(repo, version, note)
        _git(repo, "add", "CHANGELOG.md")
        _git(repo, "commit", "-m", f"chore(release): 发版 {version}——版本节+发版 tag")
    #   3. 打 tag（指向核对已前置到安全校验，此处仅新建）
    if not has_local:
        _git(repo, "tag", version)
        print(f"====tag已打====: {version} @ HEAD")
    #   4. 推发版 tag 到上游远程与镜像（镜像失败不回滚，如实上报）
    failed = [remote] if not _push_tag(repo, remote, version) else []
    failed += [m for m in also if not _push_tag(repo, m, version)]
    if failed:
        print(f"====tag推送失败====: {','.join(failed)}——请排查后手动补推 "
              f"git push <远程> {version}", file=sys.stderr)
        return 1
    #   5. 已启用配置时以远程实际引用收尾校验——版本 tag 必须在全部远程一致
    if config is not None:
        problems = verify_consistency(repo, config["remotes"], None, [version])
        if problems:
            print(f"====发版未完成====: {version} 标签未在全部远程一致——"
                  f"{'；'.join(problems)}；手动补推：git push <远程> {version}", file=sys.stderr)
            return 1
        #   6. 已启用发版同步飞书（完整形态配置，含 label）时联动发布（不捕获输出，
        #      日志直通终端；失败不回滚发版，如实上报并给人工重跑命令）；仅 remotes 的
        #      历史形态只启用远程一致性，不联动飞书
        if "label" in config:
            publish_code = subprocess.run(
                [sys.executable, str(RELEASE_PUBLISH_PATH), "--repo", str(repo), "--version", version]
            ).returncode
        else:
            publish_code = 0
        if publish_code != 0:
            print(f"====发版完成，飞书发布未完成====: {version} 已在全部远程一致；"
                  f"修复后重跑：python {RELEASE_PUBLISH_PATH} --repo {repo} --version {version}",
                  file=sys.stderr)
            return 1
    print(f"====发版完成====: {version} 可回看（git show {version} --stat）")
    return 0


def _push_tag(repo: Path, remote: str, version: str) -> bool:
    """把发版 tag 推送到指定远程（分支提交须已在该远程，tag 超前会如实报错）。

    Args:
        repo: 目标仓库根目录路径。
        remote: 远程名。
        version: 版本号（v 前缀）。
    Returns:
        True 成功；False 失败（stderr 由 git 打印）。
    """
    print(f"====tag推送====: git push {remote} {version}")
    result = subprocess.run(
        ["git", "-C", str(repo), "push", remote, version],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return result.returncode == 0


def main() -> int:
    """命令行入口：解析参数并执行发版流程。

    Returns:
        进程退出码（0 成功 / 1 失败 / 2 参数错误）。
    """
    parser = argparse.ArgumentParser(
        description="发版记录：CHANGELOG 版本节 + v tag + 推 tag（与 push_record 分离）")
    parser.add_argument("--repo", required=True, help="目标仓库根目录路径")
    parser.add_argument("--version", required=True, help="发版版本号（vX.Y.Z 或 X.Y.Z）")
    parser.add_argument("--note", default="", help="发版要点（首次建节必填）")
    parser.add_argument("--also", default="", help="镜像远程名（逗号分隔，如 github）")
    parser.add_argument("--dry-run", action="store_true", help="只预览不执行")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        print(f"====拒绝执行====: {repo} 不是 git 仓库")
        return 2
    also = [m.strip() for m in args.also.split(",") if m.strip()]
    #   加载仓库发布配置：文件不存在=未启用（正常分支）；存在但有问题=拒绝执行
    try:
        config = load_release_config(repo)
    except Exception as exc:  # ReleaseConfigError 与读取期的其他异常都指名拒绝
        print(f"====拒绝执行====: {exc}", file=sys.stderr)
        return 2
    try:
        return release(repo, args.version, args.note, also, args.dry_run, config)
    except (subprocess.CalledProcessError, RemoteSyncError) as exc:
        print(f"====执行失败====: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
