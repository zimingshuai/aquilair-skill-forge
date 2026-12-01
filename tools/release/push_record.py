"""推送即版本记录工具（三仓统一推送制度）。

用途：把每次 git push 变成可记录、可回退的版本锚点——自动完成
「生成推送序号 tag（push/YYYY-MM-DD.N）→ CHANGELOG.md 追加记录节 →
提交记录 → 推送分支与 tag」四步，替代裸 push，杜绝漏记漏锚点。

主要 Input：--repo 目标仓库路径（必填）、--note 本次推送要点（可选）、
--also 镜像远程（可选，逗号分隔——主推送走分支上游远程，--also 额外同步推送）、
--dry-run 只预览不执行（可选）。
主要 Output：远程更新 + 本地 tag 与 CHANGELOG.md 记录节；控制台输出
中文执行日志。回退方式见 CHANGELOG.md 头部说明。
远程一致性：仓库根放 release-publish.json（见 release_config.py）即启用——
镜像远程自动取配置 ∪ --also，推送前后以远程实际引用校验一致；没有未推送
提交但镜像落后时仅补推镜像（不写 CHANGELOG、不建标签）。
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
    push_refs,
    remote_refs,
    upstream_remote,
    verify_consistency,
)

# CHANGELOG 头部说明：制度与回退方法（各仓首次接入时由本工具 --init 生成）
_CHANGELOG_HEADER = """# 推送记录（CHANGELOG）

> 维护规则：**每次 push 走 `skill-forge/tools/push_record.py`**（打 tag `push/YYYY-MM-DD.N` +
> CHANGELOG 记一节 + 推送，三合一）——裸 push 视为违规。
> 回退方式：① 回看某次推送全量内容 `git show push/日期.序号 --stat`；② 回退单个文件/目录
> `git checkout push/日期.序号 -- <路径>`；③ 整体回退用 `git revert`（生成新提交，安全）；
> 禁用 `git reset --hard` 直推远程（违反只进不退）。
> 各节倒序排列（最新在上）；版本号不可变、只进不退。
"""


# ===========一、Git 操作封装==========
def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出。

    Args:
        repo: 目标仓库根目录路径。
        *args: git 子命令及其参数（如 "log", "--oneline", "-3"）。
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


def _unpushed_commits(repo: Path) -> list:
    """收集目标仓库当前未推送的提交（上游分支到 HEAD 之间）。

    Args:
        repo: 目标仓库根目录路径。
    Returns:
        [(短哈希, 提交标题), ...] 按时间正序（旧在前）；无上游分支返回 None。
    """
    #   1. 确认分支存在上游；无上游（从未推送）返回 None 由调用方提示
    upstream = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
                    "@{u}", check=False)
    if not upstream:
        return None
    #   2. 逐行解析 @{u}..HEAD 的提交清单
    lines = _git(repo, "log", "--pretty=%h|%s", "@{u}..HEAD").splitlines()
    return [tuple(line.split("|", 1)) for line in lines if "|" in line]


def _push_remote(repo: Path, remote: str, branch: str, tag_name: str) -> bool:
    """向指定远程推送分支与锚点 tag，返回是否成功（镜像同步用）。

    Args:
        repo: 目标仓库根目录路径。
        remote: 远程名（须已配置）。
        branch: 分支名。
        tag_name: 锚点 tag 名。
    Returns:
        True 推送成功；False 失败（失败时 git stderr 已如实打印到本进程 stderr）。
    """
    print(f"====镜像推送====: git push {remote} {branch} {tag_name}")
    result = subprocess.run(
        ["git", "-C", str(repo), "push", remote, branch, tag_name],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        #   失败必须让排障者看到 git 的原始报错（stderr 为空时取 stdout），不吞掉
        print(f"====镜像推送失败====: git push {remote} {branch} {tag_name}："
              f"{(result.stderr or result.stdout).strip()}", file=sys.stderr)
    return result.returncode == 0


# ===========二、锚点序号与记录生成==========
def _next_tag(repo: Path, today: str) -> str:
    """计算当天下一个推送锚点序号（push/YYYY-MM-DD.N）。

    Args:
        repo: 目标仓库根目录路径。
        today: 今日日期字符串（YYYY-MM-DD）。
    Returns:
        形如 push/2026-11-20.1 的 tag 名；同日已有 N 个则返回 N+1。
    """
    #   1. 取已有同名前缀 tag，取最大序号 +1；无则 .1
    prefix = f"push/{today}."
    existing = _git(repo, "tag", "--list", f"{prefix}*", check=False).splitlines()
    max_seq = 0
    for tag_name in existing:
        seq = tag_name[len(prefix):]
        if seq.isdigit():
            max_seq = max(max_seq, int(seq))
    return f"{prefix}{max_seq + 1}"


def _build_section(tag_name: str, commits: list, note: str) -> str:
    """拼装一次推送的 CHANGELOG 记录节（Markdown）。

    Args:
        tag_name: 本次推送锚点 tag 名。
        commits: [(短哈希, 标题), ...] 未推送提交清单（时间正序）。
        note: 用户提供的推送要点；空串时省略要点行。
    Returns:
        可直接插入 CHANGELOG 顶部的 Markdown 文本块。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"## {tag_name}（{now}）｜{len(commits)} commits"]
    for short_hash, subject in commits:
        lines.append(f"- `{short_hash}` {subject}")
    if note:
        lines.append(f"> 要点：{note}")
    return "\n".join(lines) + "\n"


def _prepend_changelog(repo: Path, section: str) -> None:
    """把记录节插入 CHANGELOG 顶部（倒序），无文件时先落制度头。

    Args:
        repo: 目标仓库根目录路径。
        section: 已拼装好的记录节文本。
    Returns:
        None。文件以 UTF-8 无 BOM 写回。
    """
    changelog = repo / "CHANGELOG.md"
    if changelog.exists():
        old = changelog.read_text(encoding="utf-8")
        #   1. 已有文件：在首个「## 」节之前插入新节，保持倒序
        idx = old.find("\n## ")
        insert_at = idx + 1 if idx != -1 else len(old.rstrip()) + 1
        new = old[:insert_at] + section + "\n" + old[insert_at:]
    else:
        #   2. 首次接入：制度头 + 首节
        new = _CHANGELOG_HEADER + "\n" + section + "\n"
    changelog.write_text(new, encoding="utf-8", newline="")


# ===========三、主流程（推送即版本）==========
def push_with_record(repo: Path, note: str, dry_run: bool, also: list,
                     config: dict | None = None) -> int:
    """执行推送即版本主流程：收集提交 → 记录 → 提交 → tag → 推送。

    Args:
        repo: 目标仓库根目录路径。
        note: 推送要点（可为空串）。
        dry_run: True 时只打印将执行的动作，不产生任何变更。
        also: 镜像远程名列表（可为空）——主推送走分支上游远程（自动适配 gitlab/origin
              等各仓命名，不硬编码），镜像在主推送成功后逐个同步推送；已启用配置时
              该列表已是「配置镜像 ∪ --also」的合并结果。
        config: 发布配置 {"remotes": [...]}；None 表示仓库未启用远程一致性。
    Returns:
        进程退出码：0 成功；1 无未推送提交、远程分叉或执行失败。
    """
    #   1. 收集未推送提交；为空或无上游时——未启用保持原拒绝；已启用转仅补镜像分支
    commits = _unpushed_commits(repo)
    if not commits:
        if config is None:
            reason = "分支无上游跟踪" if commits is None else "没有未推送的提交"
            print(f"====拒绝推送====: {repo.name} {reason}，无需记录")
            return 1
        return _sync_mirrors_only(repo, dry_run, config)
    tag_name = _next_tag(repo, datetime.now().strftime("%Y-%m-%d"))
    section = _build_section(tag_name, commits, note)
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    note_suffix = f"（要点：{note}）" if note else ""
    #   upstream_r：上游远程名（@{u} 形如 gitlab/master，取斜杠前段）——适配各仓命名
    upstream_r = upstream_remote(repo)
    mirror_suffix = f" + 镜像 {','.join(also)}" if also else ""
    plan_line = (f"====推送计划====: {repo.name} 分支 {branch} → {upstream_r}{mirror_suffix}，"
                 f"锚点 {tag_name}，{len(commits)} 个提交{note_suffix}")
    if config is not None:
        plan_line += "（含配置镜像）"
    print(plan_line)
    for short_hash, subject in commits:
        print(f"  {short_hash} {subject}")
    if dry_run:
        print("====预览结束====: --dry-run 未执行任何变更")
        return 0
    #   2. 写记录节并提交（记录提交自身不在清单内，属记账动作）
    _prepend_changelog(repo, section)
    _git(repo, "add", "CHANGELOG.md")
    _git(repo, "commit", "-m", f"chore(push): 记录 {tag_name}（{len(commits)} commits）")
    #   3. 打锚点 tag（指向含记录的提交）并连同分支一起推送
    _git(repo, "tag", tag_name)
    print(f"====推送执行====: git push {upstream_r} {branch} {tag_name}")
    _git(repo, "push", upstream_r, branch, tag_name)
    #   镜像同步：主仓锚点已立，镜像失败不回滚主推，但必须如实上报（不静默吞掉）
    failed_mirrors = [m for m in also
                      if not _push_remote(repo, m, branch, tag_name)]
    print(f"====推送完成====: 锚点 {tag_name} 已可回退（git show {tag_name} --stat）")
    if failed_mirrors:
        print(f"====镜像失败====: {','.join(failed_mirrors)} 同步失败——主仓已推送成功，"
              f"请排查该镜像网络/权限后手动补推：git push <镜像> {branch} {tag_name}", file=sys.stderr)
        return 1
    #   4. 已启用配置时以远程实际引用收尾校验——推送成功 ≠ 远程一致，必须核对
    if config is not None:
        problems = verify_consistency(repo, config["remotes"], branch,
                                      _git(repo, "tag", "--list").split())
        if problems:
            _print_problems(problems)
            return 1
    return 0


# ===========四、仅补镜像与一致性报告==========
def _print_problems(problems: list) -> None:
    """打印远程不一致清单（每条一行，输出到 stderr，不吞不掉）。

    Args:
        problems: verify_consistency 返回的中文不一致说明列表。
    Returns:
        None。
    """
    print("====远程不一致====", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)


def _sync_mirrors_only(repo: Path, dry_run: bool, config: dict) -> int:
    """无未推送提交时的仅补镜像分支：把落后镜像补齐，不动本地历史与记录。

    对配置里的每个远程分类（一致/落后/分叉）：有分叉拒绝同步；全部一致按
    原拒绝信息返回；否则补推落后的分支与缺失标签，并以远程实际引用收尾校验。
    本分支不写 CHANGELOG、不建新标签、不提交。

    Args:
        repo: 目标仓库根目录路径。
        dry_run: True 时只打印补推计划，不执行任何推送。
        config: 发布配置 {"remotes": [...]}。
    Returns:
        进程退出码：0 补齐成功或预览完成；1 分叉拒绝、补推后仍不一致或无上游。
    Raises:
        RemoteSyncError: 远程不可达或本地引用解析失败时抛出。
    """
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    local_branch_sha = local_sha(repo, f"refs/heads/{branch}")
    all_tags = _git(repo, "tag", "--list").split()
    local_tag_shas = {t: local_sha(repo, f"refs/tags/{t}") for t in all_tags}
    #   1. 逐远程分类：一致 / 落后（需补分支或标签）/ 分叉（拒绝自动同步）
    diverged = []       # 分叉说明列表（远程分支不是本地祖先或本地无此对象）
    plan = {}           # 远程名 → 需补推的引用列表（refs/heads/* 与 refs/tags/*）
    for remote in config["remotes"]:
        refs_map = remote_refs(repo, remote,
                               [f"refs/heads/{branch}"] + [f"refs/tags/{t}" for t in all_tags])
        remote_branch_sha = refs_map.get(f"refs/heads/{branch}")
        to_push = []  # 该远程需要补推的引用
        if remote_branch_sha is None:
            # 远程无此分支：直接补推即可，无历史冲突风险
            to_push.append(f"refs/heads/{branch}")
        elif remote_branch_sha != local_branch_sha and not is_ancestor(
                repo, remote_branch_sha, local_branch_sha):
            # 远程分支指向本地不存在的对象、或不是本地分支的祖先 = 分叉，人工裁决
            diverged.append(
                f"远程 {remote} 分支 {branch} 指向 {remote_branch_sha[:12]}，"
                f"不是本地分支 {local_branch_sha[:12]} 的祖先（本地落后于远程，或两边已分叉）——需人工核对后再同步")
        elif remote_branch_sha != local_branch_sha:
            to_push.append(f"refs/heads/{branch}")
        for tag_name in all_tags:
            remote_tag_sha = refs_map.get(f"refs/tags/{tag_name}")
            if remote_tag_sha is None:
                to_push.append(f"refs/tags/{tag_name}")
            elif remote_tag_sha != local_tag_shas[tag_name]:
                diverged.append(
                    f"远程 {remote} 标签 {tag_name} 指向 {remote_tag_sha[:12]}，"
                    f"本地为 {local_tag_shas[tag_name][:12]}（同名标签指向不同）——标签不可变，需人工核对")
        plan[remote] = to_push
    if diverged:
        print(f"====拒绝同步====: {repo.name} 与远程历史不一致", file=sys.stderr)
        for item in diverged:
            print(f"  {item}", file=sys.stderr)
        return 1
    if not any(plan.values()):
        print(f"====拒绝推送====: {repo.name} 没有未推送的提交，无需记录")
        return 1
    print("====仅补镜像====: 没有未推送的提交，只补齐落后镜像（不写 CHANGELOG、不建新标签）")
    for remote, refs in plan.items():
        if refs:
            labels = ["分支 " + branch if r == f"refs/heads/{branch}" else
                      "标签 " + r[len("refs/tags/"):] for r in refs]
            print(f"  {remote}: 补推 {'、'.join(labels)}")
    if dry_run:
        print("====预览结束====: --dry-run 未执行任何变更")
        return 0
    #   2. 逐远程补推，随后以远程实际引用核对，仍有差异如实报错（不静默放行）
    for remote, refs in plan.items():
        if refs:
            push_refs(repo, remote, refs)
    problems = verify_consistency(repo, config["remotes"], branch, all_tags)
    if problems:
        _print_problems(problems)
        return 1
    print("====镜像补齐====: 全部配置远程与本地一致")
    return 0


def main() -> int:
    """命令行入口：解析参数并执行推送即版本流程。

    Returns:
        进程退出码（0 成功 / 1 失败 / 2 参数错误）。
    """
    parser = argparse.ArgumentParser(
        description="推送即版本：tag + CHANGELOG + push 三合一（替代裸 push）")
    parser.add_argument("--repo", required=True, help="目标仓库根目录路径")
    parser.add_argument("--note", default="", help="本次推送要点（记入 CHANGELOG）")
    parser.add_argument("--dry-run", action="store_true", help="只预览不执行")
    parser.add_argument("--also", default="", help="镜像远程（逗号分隔，如 github；主推送走上游远程）")
    args = parser.parse_args()
    # resolve()：把相对路径（如 .）转为绝对路径，保证仓库名显示正确
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        print(f"====拒绝执行====: {repo} 不是 git 仓库")
        return 2
    #   also 解析：保持命令行原值顺序，合并放在配置加载之后
    also = [m.strip() for m in args.also.split(",") if m.strip()]
    #   加载仓库发布配置：文件不存在=未启用（正常分支）；存在但有问题=拒绝执行
    try:
        config = load_release_config(repo)
    except Exception as exc:  # ReleaseConfigError 与读取期的其他异常都指名拒绝
        print(f"====拒绝执行====: {exc}", file=sys.stderr)
        return 2
    #   镜像远程合并：已启用时为「配置镜像 ∪ --also」，未启用保持命令行原值
    if config is not None:
        also = mirror_remotes(repo, config["remotes"], also)
    #   远程名合法性校验（臆造远程名直接拒绝，防镜像静默漏推）——放在合并之后
    if also:
        remotes = _git(repo, "remote").split()
        bad = [m for m in also if m not in remotes]
        if bad:
            print(f"====拒绝执行====: 镜像远程不存在 {','.join(bad)}——已配置远程: {' '.join(remotes)}")
            return 2
    try:
        return push_with_record(repo, args.note, args.dry_run, also, config)
    except (subprocess.CalledProcessError, RemoteSyncError) as exc:
        print(f"====执行失败====: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
