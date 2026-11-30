"""发版后自动同步飞书的发布脚本（独立入口，发版工具在标签一致后调用）。

用途：在一次发版的标签已推齐全部远程之后，把本次发版同步到飞书——读标签里的
CHANGELOG 版本节、导出标签快照、按配置产出工件（源码快照 / 打包命令 / diffstat）、
定位安装包文件，再调用 release_publish_docs 把新条目、附件、总览表、主文档清单
与更新说明写入两篇飞书文档，最后按配置发送通知。--dry-run 全程只读（仅读取
飞书文档做幂等判断），不产生任何写入。任何一步失败即整体失败并指明步骤与原因。

主要 Input：--repo 目标仓库路径（必填）、--version 发版标签 vX.Y.Z（必填）、
--config 配置文件路径（可选，默认仓库根 release-publish.json）、--dry-run 只预览。
主要 Output：两篇飞书文档的同步写入与一条通知（正式模式）；控制台中文执行日志；
进程退出码 0 成功 / 1 失败。
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from release_config import load_release_config
from release_publish_docs import ReleasePublishError, sync_all
import release_publish_feishu as feishu
from remote_sync import verify_consistency

# RELEASE_TAG_GLOB：发版标签的 git 匹配模式——只有 v 前缀标签参与「上一发版标签」判定
#（push/YYYY-MM-DD.N 等日常推送锚点不是发版，必须排除）
RELEASE_TAG_GLOB = "v*"
# SECTION_HEADER_PREFIX：CHANGELOG 版本节标题行的行首前缀（协议字面量）
SECTION_HEADER_PREFIX = "## "
# DATE_IN_TITLE_PATTERN：版本节标题行里的发版日期形态（YYYY-MM-DD）
DATE_IN_TITLE_PATTERN = r"（(\d{4}-\d{2}-\d{2})）"
# LIST_MARKER_PATTERN：行首列表标记（- * + 与 数字. 数字) ），notes_plain 转换用
LIST_MARKER_PATTERN = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)")
# QUOTE_MARKER_PATTERN：行首引用标记（> ），notes_plain 转换用
QUOTE_MARKER_PATTERN = re.compile(r"^>\s?")
# LINK_PATTERN：Markdown 链接 [文字](链接)，notes_plain 转换时只保留文字
LINK_PATTERN = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# COMMAND_OUTPUT_TAIL：打包命令失败时附带的 stdout/stderr 末尾字符数上限
COMMAND_OUTPUT_TAIL = 2000


# ===========一、Git 操作封装==========
def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出（strip 后）。

    Args:
        repo: 目标仓库根目录路径。
        *args: git 子命令及其参数。
        check: 为 False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出；check=False 且失败时返回空串。
    Raises:
        subprocess.CalledProcessError: check=True 且命令返回非零时抛出。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, "git " + " ".join(args),
                                            result.stderr)
    return result.stdout.strip()


def _git_raw(repo: Path, *args: str) -> str:
    """执行 git 子命令并返回未 strip 的原始标准输出（diffstat 等要保留原始形态）。

    Args:
        repo: 目标仓库根目录路径。
        *args: git 子命令及其参数。
    Returns:
        原始标准输出。
    Raises:
        ReleasePublishError: 命令返回非零时抛出（附 stderr）。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise ReleasePublishError("产出工件",
                                  f"git {' '.join(args)} 失败：{(result.stderr or '').strip()}")
    return result.stdout


def _fail(step: str, reason: str) -> ReleasePublishError:
    """构造带步骤名的发布失败异常（统一失败出口）。

    Args:
        step: 步骤名。
        reason: 中文原因。
    Returns:
        ReleasePublishError 实例。
    """
    return ReleasePublishError(step, reason)


# ===========二、版本节与标签解析==========
def read_version_section(repo: Path, version: str) -> tuple:
    """读标签里的 CHANGELOG 版本节（不读工作区），返回（日期, 正文 Markdown）。

    Args:
        repo: 目标仓库根目录路径。
        version: 发版标签（v 前缀）。
    Returns:
        (YYYY-MM-DD 日期字符串, 版本节正文原样文本)。
    Raises:
        ReleasePublishError: 标签里没有 CHANGELOG、版本节缺失/不唯一、标题行无日期
            或正文为空时抛出。
    """
    try:
        content = _git(repo, "show", f"{version}:CHANGELOG.md")
    except subprocess.CalledProcessError as exc:
        raise _fail("读版本节", f"git show {version}:CHANGELOG.md 失败（标签里可能没有 CHANGELOG）：{exc.stderr}") from exc
    lines = content.splitlines()
    section_prefix = f"{SECTION_HEADER_PREFIX}{version}（"  # 版本节标题行前缀
    hits = [i for i, line in enumerate(lines) if line.startswith(section_prefix)]
    if not hits:
        raise _fail("读版本节", f"CHANGELOG 里找不到行首为「{section_prefix}」的版本节")
    if len(hits) > 1:
        raise _fail("读版本节", f"版本节「{section_prefix}」命中 {len(hits)} 行（要求唯一）")
    title_line = lines[hits[0]]  # 版本节标题行（日期从中提取）
    body_lines = []  # 正文行累积（到下一个「## 」标题行之前）
    for line in lines[hits[0] + 1:]:
        if line.startswith(SECTION_HEADER_PREFIX):
            break
        body_lines.append(line)
    notes_md = "\n".join(body_lines).strip()  # 版本节正文（去首尾空白）
    if not notes_md:
        raise _fail("读版本节", "版本节正文为空")
    matched = re.search(DATE_IN_TITLE_PATTERN, title_line)
    if not matched:
        raise _fail("读版本节", f"版本节标题行「{title_line}」里找不到（YYYY-MM-DD）日期")
    return matched.group(1), notes_md


def previous_release_tag(repo: Path, version: str) -> str:
    """取上一发版标签（在本次标签父提交可达的 v* 标签里取版本号最大的）。

    Args:
        repo: 目标仓库根目录路径。
        version: 本次发版标签（v 前缀）。
    Returns:
        上一发版标签名。
    Raises:
        ReleasePublishError: 一个可达的发版标签都找不到时抛出。
    """
    listing = _git(repo, "tag", "--list", RELEASE_TAG_GLOB,
                   "--merged", f"{version}^", "--sort=-v:refname")
    tags = listing.split()  # 可达发版标签（版本号降序）
    if not tags:
        raise _fail("上一发版标签", "找不到上一发版标签")
    return tags[0]


# ===========三、快照导出与工件产出==========
def export_snapshot(repo: Path, workdir: Path, version: str) -> Path:
    """把标签树导出为 zip 并解到临时快照目录（全程不写仓库目录）。

    Args:
        repo: 目标仓库根目录路径。
        workdir: 本次发布的临时工作目录。
        version: 发版标签（v 前缀）。
    Returns:
        快照目录路径（workdir/snapshot）。
    Raises:
        ReleasePublishError: git archive 失败或解出的快照为空时抛出。
    """
    zip_path = workdir / "src.zip"  # 标签树 zip 导出文件
    result = subprocess.run(["git", "-C", str(repo), "archive", "--format=zip",
                             str(version), "-o", str(zip_path)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise _fail("导出快照", f"git archive 失败：{(result.stderr or '').strip()}")
    snapshot_dir = workdir / "snapshot"  # 快照解压目录
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(snapshot_dir)
    if not snapshot_dir.exists() or not any(snapshot_dir.rglob("*")):
        raise _fail("导出快照", "快照解压后为空")
    return snapshot_dir


def _walk_files(directory: Path) -> set:
    """收集目录下全部文件的绝对路径集合（工件目录前后对比用）。

    Args:
        directory: 待收集的目录。
    Returns:
        {文件绝对路径, ...}。
    """
    return {path for path in directory.rglob("*") if path.is_file()}


def _build_command_artifact(repo: Path, snapshot_dir: Path, artifacts_dir: Path,
                            item: dict, version: str, version_number: str) -> list:
    """执行打包命令工件：在快照目录运行命令并校验产出与清单版本。

    Args:
        repo: 目标仓库根目录路径（报错信息定位用）。
        snapshot_dir: 标签快照目录（命令工作目录）。
        artifacts_dir: 工件输出目录。
        item: command 类型工件配置（command 数组与 manifest 路径）。
        version: 发版标签（日志用）。
        version_number: 去前导 v 的版本号（清单 version 字段比对基准）。
    Returns:
        命令新增的工件文件路径列表。
    Raises:
        ReleasePublishError: 命令失败（附输出末尾）、没有产出新文件、清单缺失/
            非法或清单版本与标签不符时抛出。
    """
    before = _walk_files(artifacts_dir)  # 执行前工件目录文件集合
    command = [part.replace("{out_dir}", str(artifacts_dir)).replace("{python}", sys.executable)
               for part in item["command"]]  # 占位符替换后的完整命令
    result = subprocess.run(command, cwd=snapshot_dir, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise _fail("产出工件",
                    f"打包命令失败（退出码 {result.returncode}）："
                    f"stdout 末尾={result.stdout[-COMMAND_OUTPUT_TAIL:]!r}；"
                    f"stderr 末尾={result.stderr[-COMMAND_OUTPUT_TAIL:]!r}")
    created = sorted(_walk_files(artifacts_dir) - before)  # 命令新增的文件
    if not created:
        raise _fail("产出工件", "打包命令没有在工件目录产出任何新文件")
    manifest_path = snapshot_dir / item["manifest"]  # 快照内的清单文件
    if not manifest_path.is_file():
        raise _fail("产出工件", f"清单文件不存在：{item['manifest']}")
    try:
        manifest_version = json.loads(manifest_path.read_text(encoding="utf-8"))["version"]
    except (ValueError, OSError, KeyError) as exc:
        raise _fail("产出工件", f"清单 {item['manifest']} 读取或解析失败：{exc}") from exc
    if manifest_version != version_number:
        raise _fail("产出工件",
                    f"清单 version={manifest_version!r} 与发版标签 {version}（去 v 为 "
                    f"{version_number!r}）不一致")
    return created


def build_artifacts(repo: Path, snapshot_dir: Path, artifacts_dir: Path,
                    config: dict, version: str, prev_tag: str) -> list:
    """按配置顺序产出全部工件，返回工件文件路径列表。

    Args:
        repo: 目标仓库根目录路径。
        snapshot_dir: 标签快照目录。
        artifacts_dir: 工件输出目录（已存在）。
        config: 完整发布配置。
        version: 本次发版标签。
        prev_tag: 上一发版标签（diffstat 用）。
    Returns:
        工件文件路径列表（按配置顺序）。
    Raises:
        ReleasePublishError: 任一工件产出失败时抛出。
    """
    version_number = version[1:] if version.startswith("v") else version  # 去 v 版本号
    results = []  # 工件路径累积列表
    for item in config["artifacts"]:
        artifact_type = item["type"]  # 工件类型（配置校验已限定三种）
        if artifact_type == "source_snapshot":
            out_path = artifacts_dir / f"{config['label']}-{version}-src.zip"  # 源码快照 zip
            result = subprocess.run(
                ["git", "-C", str(repo), "archive", "--format=zip",
                 f"--prefix={config['label']}-{version}/", str(version), "-o", str(out_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            if result.returncode != 0:
                raise _fail("产出工件", f"源码快照导出失败：{(result.stderr or '').strip()}")
            results.append(out_path)
        elif artifact_type == "command":
            results.extend(_build_command_artifact(repo, snapshot_dir, artifacts_dir,
                                                   item, version, version_number))
        elif artifact_type == "diffstat":
            out_path = artifacts_dir / f"{config['label']}-{version}-diffstat.txt"  # diffstat 文本
            stat_text = _git_raw(repo, "diff", "--stat", f"{prev_tag}..{version}")
            out_path.write_text(stat_text, encoding="utf-8", newline="")
            results.append(out_path)
    return results


# ===========四、文本准备与安装包定位==========
def plain_notes(notes_md: str) -> str:
    """把版本节正文转成纯文本摘要 notes_plain（供总览摘要与通知）。

    处理规则（逐行）：去空行；去行首列表标记与引用标记；去加粗标记 ** 与 __；
    去行内代码反引号；链接 [文字](链接) 只留文字；去首尾空白；各行以「；」连接。
    除此之外的写法原样保留。

    Args:
        notes_md: 版本节正文（Markdown 原样）。
    Returns:
        纯文本摘要。
    """
    pieces = []  # 非空行转换结果累积
    for line in notes_md.splitlines():
        if not line.strip():
            continue
        text = LIST_MARKER_PATTERN.sub("", line)  # 去行首列表标记
        text = QUOTE_MARKER_PATTERN.sub("", text)  # 去行首引用标记
        text = text.replace("**", "").replace("__", "")  # 去加粗标记
        text = text.replace("`", "")  # 去行内代码反引号
        text = LINK_PATTERN.sub(r"\1", text)  # 链接只留文字
        text = text.strip()
        if text:
            pieces.append(text)
    return "；".join(pieces)


def resolve_package_name(config: dict, tag: str) -> str:
    """按 package_name_template 用标签的去 v 版本号格式化安装包文件名。

    Args:
        config: 完整发布配置。
        tag: 发版标签（vX.Y.Z）。
    Returns:
        安装包文件名（如 aquilair-fde-0.6.1.zip）。
    """
    version_number = tag[1:] if tag.startswith("v") else tag  # 去 v 版本号
    return config["install"]["package_name_template"].replace(
        "{version_number}", version_number)


# ===========五、主流程==========
def verify_publish_ready(repo: Path, config: dict, version: str) -> None:
    """发布前置校验：标签存在且在配置的全部远程一致。

    Args:
        repo: 目标仓库根目录路径。
        config: 完整发布配置（取 remotes）。
        version: 发版标签。
    Raises:
        ReleasePublishError: 标签不存在或未在全部远程一致时抛出。
    """
    if not _git(repo, "rev-parse", "--verify", f"{version}^{{commit}}", check=False):
        raise _fail("发布校验", f"标签 {version} 不存在（先完成发版打标签）")
    problems = verify_consistency(repo, config["remotes"], None, [version])
    if problems:
        raise _fail("发布校验", f"标签未在全部远程一致，先完成发版同步：{'；'.join(problems)}")


def _build_ctx(config: dict, version: str, prev_tag: str, date: str, notes_md: str,
               notes_plain: str, artifacts: list, package_file: Path, workdir: Path,
               dry_run: bool) -> dict:
    """组装 release_publish_docs 的同步上下文（含两篇文档当前快照）。

    Args:
        config: 完整发布配置。
        version: 本次发版标签。
        prev_tag: 上一发版标签。
        date: 发版日期（YYYY-MM-DD）。
        notes_md: 版本节正文。
        notes_plain: 纯文本摘要。
        artifacts: 工件路径列表。
        package_file: 安装包文件路径。
        workdir: 内容文件工作目录。
        dry_run: 是否只读预览。
    Returns:
        同步上下文字典。
    """
    return {
        "dry_run": dry_run, "workdir": workdir, "config": config,
        "changelog_url": config["changelog_doc_url"],  # 版本记录文档地址
        "install_url": config["install_doc_url"],  # 主文档地址
        "changelog": feishu.read_doc(config["changelog_doc_url"]),  # 版本记录文档快照
        "install": feishu.read_doc(config["install_doc_url"]),  # 主文档快照
        "label": config["label"], "version": version,
        "version_number": version[1:] if version.startswith("v") else version,
        "prev_tag": prev_tag, "date": date,
        "notes_md": notes_md, "notes_plain": notes_plain,
        "artifacts": artifacts, "package_file": package_file,
        "old_package": resolve_package_name(config, prev_tag),  # 旧包名
        "new_package": package_file.name,  # 新包名
    }


def _print_dry_run_preview(config: dict, version: str, date: str, notes_plain: str,
                           artifacts: list) -> None:
    """打印 dry-run 预览：条目标题与工件清单（文件名/字节数/SHA256）。

    Args:
        config: 完整发布配置。
        version: 本次发版标签。
        date: 发版日期。
        notes_plain: 纯文本摘要。
        artifacts: 工件路径列表。
    """
    entry_title = f"{config['record']['title_prefix']} {version}（{date}）"  # 条目标题
    print(f"====发布预览====: 条目标题={entry_title}")
    print(f"[预览] notes_plain: {notes_plain}")
    for artifact in artifacts:
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()  # 工件 SHA256
        print(f"[预览] 工件 {artifact.name}（{artifact.stat().st_size} 字节，SHA256={digest}）")


def run(repo: Path, version: str, config_path: Path | None = None,
        dry_run: bool = False) -> None:
    """发布主流程：校验 → 读版本节 → 快照 → 工件 → 文档同步与通知。

    Args:
        repo: 目标仓库根目录路径。
        version: 发版版本号（容错裸版本号，内部统一加 v 前缀）。
        config_path: 显式配置文件路径；None 用仓库根 release-publish.json。
    Raises:
        ReleasePublishError: 任一步骤失败时抛出（步骤名与中文原因）。
        feishu.FeishuPublishError: 飞书原语层失败时冒泡（主入口统一转失败输出）。
    """
    version = version if version.startswith("v") else "v" + version  # 归一发版标签
    print(f"====发布校验====: {repo.name} {version}")
    config = load_release_config(repo, config_path)
    if config is None:
        raise _fail("发布校验", "仓库未启用 release-publish.json（完整形态配置），无法同步飞书")
    if "label" not in config:
        raise _fail("发布校验", "配置为仅远程一致性形态（只含 remotes），未启用发版同步飞书"
                                "（补全完整形态配置后重试）")
    verify_publish_ready(repo, config, version)
    date, notes_md = read_version_section(repo, version)
    prev_tag = previous_release_tag(repo, version)
    print(f"====读版本节====: 日期={date}，正文 {len(notes_md)} 字符；上一发版标签={prev_tag}")
    notes_plain = plain_notes(notes_md)  # 纯文本摘要
    with tempfile.TemporaryDirectory(prefix="release-publish-") as tmp:
        workdir = Path(tmp)  # 本次发布临时工作目录（结束自动清理）
        snapshot_dir = export_snapshot(repo, workdir, version)
        artifacts_dir = workdir / "artifacts"  # 工件输出目录
        artifacts_dir.mkdir()
        artifacts = build_artifacts(repo, snapshot_dir, artifacts_dir, config, version, prev_tag)
        package_file = artifacts_dir / resolve_package_name(config, version)  # 安装包文件
        if not package_file.is_file():
            raise _fail("定位安装包",
                        f"配置的工件没有产出预期的安装包：{package_file.name}（工件目录: "
                        f"{', '.join(a.name for a in artifacts) or '（空）'}）")
        print(f"====定位安装包====: {package_file.name}（旧包名 "
              f"{resolve_package_name(config, prev_tag)}）")
        if dry_run:
            _print_dry_run_preview(config, version, date, notes_plain, artifacts)
        ctx = _build_ctx(config, version, prev_tag, date, notes_md, notes_plain,
                         artifacts, package_file, workdir, dry_run)
        sync_all(ctx)
    if not dry_run:
        print(f"====飞书发布完成====: {config['label']} {version}")


# ===========六、命令行入口==========
def main() -> int:
    """命令行入口：解析参数并执行发布流程。

    Returns:
        进程退出码（0 成功 / 1 失败 / 2 参数或仓库错误）。
    """
    parser = argparse.ArgumentParser(
        description="发版同步飞书：读标签版本节与工件，写入两篇飞书文档并发通知")
    parser.add_argument("--repo", required=True, help="目标仓库根目录路径")
    parser.add_argument("--version", required=True, help="发版标签（vX.Y.Z）")
    parser.add_argument("--config", default=None,
                        help="配置文件路径（默认仓库根的 release-publish.json）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只读预览：打印判断与工件摘要，不写文档不发通知")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        print(f"====拒绝执行====: {repo} 不是 git 仓库")
        return 2
    try:
        run(repo, args.version, Path(args.config).resolve() if args.config else None,
            args.dry_run)
    except ReleasePublishError as exc:
        print(f"====飞书发布失败====: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # 原语层与意外异常统一转失败输出，如实打印类型不掩盖
        print(f"====飞书发布失败====: 步骤=本地流程与飞书调用；"
              f"原因={type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
