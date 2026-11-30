"""远程一致性的读取、比较与补推（纯 git 操作）。

用途：为 push_record / release_record 提供远程状态读取与比对能力——
镜像远程合并（mirror_remotes）、远程引用读取（remote_refs）、本地/远程
一致性比对（verify_consistency）、缺失标签发现（missing_tags）、祖先判定
（is_ancestor）与分批补推（push_refs）。本模块只做 git 操作与数据返回，
不打印多余内容；git 调用失败一律抛中文异常并带 stderr，绝不吞掉。

主要 Input：目标仓库根目录路径（repo）、远程名、引用名列表（refs/heads/*、refs/tags/*）。
主要 Output：远程引用字典、不一致说明列表、缺失标签列表、祖先判定布尔值、
补推是否全部成功；失败时抛 RemoteSyncError（中文消息，含 stderr）。
"""

import subprocess
import sys
from pathlib import Path

# PUSH_BATCH_SIZE：单次 git push 的引用数上限——超过则分批推送，
# 避免命令行过长与传输协议对单次引用数的限制（协议层面保守阈值）
PUSH_BATCH_SIZE = 20


# ===========一、异常定义==========
class RemoteSyncError(Exception):
    """远程读取或本地引用解析失败——消息为中文并携带 git stderr，供人工排查。"""


# ===========二、Git 操作封装==========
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
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, "git " + " ".join(args), result.stderr
        )
    return result.stdout.strip()


def upstream_remote(repo: Path) -> str:
    """取当前分支上游远程名（@{u} 形如 gitlab/master，取斜杠前段）。

    Args:
        repo: 目标仓库根目录路径。
    Returns:
        上游远程名字符串。
    Raises:
        RemoteSyncError: 当前分支无上游跟踪时抛出。
    """
    upstream_ref = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
                        "@{u}", check=False)
    if not upstream_ref:
        raise RemoteSyncError("当前分支无上游跟踪，无法确定上游远程（先 git push -u <远程> <分支>）")
    return upstream_ref.split("/", 1)[0]


def remote_refs(repo: Path, remote: str, refs: list) -> dict:
    """读取远程上一组引用的实际 SHA（git ls-remote，以远程实际状态为准）。

    Args:
        repo: 目标仓库根目录路径。
        remote: 远程名。
        refs: 引用名列表（完整形式，如 refs/heads/master、refs/tags/v0.1.0）。
    Returns:
        {引用名: 完整 SHA}——远程没有的引用不出现在结果里。
    Raises:
        RemoteSyncError: ls-remote 返回非零（远程不可达/无权限等），消息带 stderr。
    """
    result = subprocess.run(
        ["git", "-C", str(repo), "ls-remote", remote, *refs],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RemoteSyncError(
            f"git ls-remote {remote} 失败：{(result.stderr or result.stdout).strip()}")
    refs_map = {}  # 引用名 → 远程完整 SHA（只含远程真实存在的引用）
    for line in result.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if name:
            refs_map[name] = sha
    return refs_map


def local_sha(repo: Path, ref: str) -> str:
    """解析本地引用的完整 SHA（--verify 保证不存在时报错而非回显原文）。

    Args:
        repo: 目标仓库根目录路径。
        ref: 本地引用名（如 refs/heads/master、refs/tags/v0.1.0）。
    Returns:
        引用指向的完整 SHA。
    Raises:
        RemoteSyncError: 引用不存在时抛出。
    """
    sha = _git(repo, "rev-parse", "--verify", ref, check=False)
    if not sha:
        raise RemoteSyncError(f"本地引用不存在：{ref}")
    return sha


def _local_tag_shas(repo: Path) -> dict:
    """批量取本地全部标签的 SHA（git show-ref --tags，一次进程）。

    Args:
        repo: 目标仓库根目录路径。
    Returns:
        {标签名: SHA}——附注标签为 tag 对象 SHA，与 ls-remote 口径一致；无标签返回空字典。
    """
    lines = _git(repo, "show-ref", "--tags", check=False).splitlines()
    tag_shas = {}  # 标签名 → 本地 SHA
    for line in lines:
        sha, _, name = line.partition(" ")
        if name.startswith("refs/tags/"):
            tag_shas[name[len("refs/tags/"):]] = sha
    return tag_shas


# ===========三、一致性比较==========
def verify_consistency(repo: Path, remotes: list, branch: str | None,
                       tags: list | None) -> list:
    """逐个远程比较分支与标签的实际引用，返回中文不一致说明列表。

    Args:
        repo: 目标仓库根目录路径。
        remotes: 待比较的远程名列表。
        branch: 要比较的分支名；None 时不比较分支。
        tags: 要比较的标签名列表；None 时不比较标签。
    Returns:
        中文不一致说明列表（每条写明远程名、引用名、本地 SHA 短哈希、
        远程 SHA 短哈希或"远程缺失"）；全部一致返回空列表。
    Raises:
        RemoteSyncError: 任一远程不可达时抛出（不得吞掉）。
    """
    #   1. 准备本地基准 SHA（分支单个，标签批量）
    local_branch_sha = local_sha(repo, f"refs/heads/{branch}") if branch else None
    tag_shas = _local_tag_shas(repo) if tags else {}
    problems = []  # 不一致说明累积列表
    #   2. 逐远程一次 ls-remote 取回全部待比引用，再逐项比对
    for remote in remotes:
        wanted = []
        if branch:
            wanted.append(f"refs/heads/{branch}")
        if tags:
            wanted.extend(f"refs/tags/{t}" for t in tags)
        refs_map = remote_refs(repo, remote, wanted)
        if branch:
            remote_sha = refs_map.get(f"refs/heads/{branch}")
            if remote_sha is None:
                problems.append(f"远程 {remote} 分支 {branch} 远程缺失（本地 {local_branch_sha[:12]}）")
            elif remote_sha != local_branch_sha:
                problems.append(
                    f"远程 {remote} 分支 {branch} 指向 {remote_sha[:12]}，本地为 {local_branch_sha[:12]}")
        if tags:
            for tag_name in tags:
                remote_sha = refs_map.get(f"refs/tags/{tag_name}")
                local_ref_sha = tag_shas[tag_name]
                if remote_sha is None:
                    problems.append(f"远程 {remote} 标签 {tag_name} 远程缺失（本地 {local_ref_sha[:12]}）")
                elif remote_sha != local_ref_sha:
                    problems.append(
                        f"远程 {remote} 标签 {tag_name} 指向 {remote_sha[:12]}，本地为 {local_ref_sha[:12]}"
                        f"（同名标签指向不同）")
    return problems


def missing_tags(repo: Path, remote: str) -> list:
    """找本地有、指定远程没有的标签。

    Args:
        repo: 目标仓库根目录路径。
        remote: 远程名。
    Returns:
        缺失标签名列表（保持 git tag --list 顺序）。
    Raises:
        RemoteSyncError: ls-remote --tags 返回非零时抛出，不得吞掉。
    """
    local_tags = _git(repo, "tag", "--list").split()
    if not local_tags:
        return []
    result = subprocess.run(
        ["git", "-C", str(repo), "ls-remote", "--tags", remote],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RemoteSyncError(
            f"git ls-remote --tags {remote} 失败：{(result.stderr or result.stdout).strip()}")
    remote_names = set()  # 远程已有标签名集合（忽略 ^{} 剥离引用——附注标签的指向行）
    for line in result.stdout.splitlines():
        _, _, name = line.partition("\t")
        if name and not name.endswith("^{}"):
            remote_names.add(name)
    return [t for t in local_tags if f"refs/tags/{t}" not in remote_names]


def is_ancestor(repo: Path, ancestor_sha: str, descendant_sha: str) -> bool:
    """判断一个提交是否是另一个提交的祖先（或二者相等）。

    Args:
        repo: 目标仓库根目录路径。
        ancestor_sha: 待判定的祖先端提交 SHA。
        descendant_sha: 待判定的后代端提交 SHA。
    Returns:
        True 表示是祖先或相等；False 表示不是祖先、或祖先端对象在本地不存在。
    """
    #   1. 先确认祖先端提交对象在本地存在（远程可能在本地没有此对象）
    check = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", f"{ancestor_sha}^{{commit}}"],
        capture_output=True,
    )
    if check.returncode != 0:
        return False
    #   2. merge-base --is-ancestor 判定祖先关系（退出码 0 即成立）
    merge_base = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor",
         ancestor_sha, descendant_sha],
        capture_output=True,
    )
    return merge_base.returncode == 0


# ===========四、补推==========
def push_refs(repo: Path, remote: str, refs: list) -> bool:
    """把一组引用补推到指定远程，按 PUSH_BATCH_SIZE 分批执行。

    Args:
        repo: 目标仓库根目录路径。
        remote: 远程名。
        refs: 完整引用名列表（refs/heads/*、refs/tags/*）。
    Returns:
        True 全部批次成功；False 任一批失败（失败批次带 stderr 打印，不吞掉）。
    """
    all_ok = True
    for start in range(0, len(refs), PUSH_BATCH_SIZE):
        batch = refs[start:start + PUSH_BATCH_SIZE]
        print(f"====补推====: git push {remote} {len(batch)} 个引用")
        result = subprocess.run(
            ["git", "-C", str(repo), "push", remote, *batch],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            all_ok = False
            print(f"====补推失败====: git push {remote}："
                  f"{(result.stderr or result.stdout).strip()}", file=sys.stderr)
    return all_ok


def mirror_remotes(repo: Path, configured: list | None, cli_also: list) -> list:
    """计算本次需要镜像同步的远程列表 = 配置镜像（去掉上游）∪ 命令行 --also。

    Args:
        repo: 目标仓库根目录路径（用于确定上游远程）。
        configured: 配置里的远程名列表；None 表示未启用（原样返回 cli_also）。
        cli_also: 命令行 --also 指定的远程名列表。
    Returns:
        去重排序后的镜像远程名列表。
    Raises:
        RemoteSyncError: 已启用但当前分支无上游跟踪时抛出。
    """
    if configured is None:
        return list(cli_also)
    upstream = upstream_remote(repo)
    for item in cli_also:
        if item not in configured:
            print(f"====提示====: 远程 {item} 不在 release-publish.json 的 remotes 中，只在本次同步")
    #   配置远程去掉上游（主推送已覆盖）后与命令行取并集，去重排序保证确定性
    return sorted({r for r in configured if r != upstream} | set(cli_also))


# ===========五、模块调试入口==========
if __name__ == "__main__":
    # demo_repo：用当前目录演示只读能力，人工观察上游远程与缺失标签
    demo_repo = Path(".").resolve()
    print(f"上游远程: {upstream_remote(demo_repo)}")
    print(f"上游缺失标签: {missing_tags(demo_repo, upstream_remote(demo_repo))}")
