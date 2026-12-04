"""发版同步飞书的准备段（标签解析 / 快照导出 / 工件产出 / 组合版本与包清单读取）。

用途：为 release_publish 主流程提供非编排的全部准备能力——CHANGELOG 版本节读取、
上一发版标签解析、发布前置远程一致性校验、标签快照导出、按配置产出工件（源码
快照 / 打包命令 / diffstat）、notes_plain 纯文本转换、单包与多包安装包文件名解析、
多包两代包清单读取与组合版本合成。git 调用失败一律抛带步骤名的 ReleasePublishError，
绝不静默吞掉；本模块不含主流程编排与命令行入口（见 release_publish.py）。

主要 Input：目标仓库根目录路径（repo）、发版标签（version）、标签快照目录
（snapshot_dir）、工件输出目录（artifacts_dir）、完整发布配置（config）。
主要 Output：版本节（日期, 正文）、上一发版标签、快照目录、工件路径列表、
notes_plain、组合版本文本、{包名: 版本}、{包名: zip 名}；失败抛 ReleasePublishError。
"""

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from release_publish_docs import ReleasePublishError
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
# PACKAGE_VERSION_PATTERN：包版本号合法形态（非空 数字.数字.数字；组合版本分组前断言）
PACKAGE_VERSION_PATTERN = re.compile(r"\d+\.\d+\.\d+")
# COMPOSITE_SEPARATOR：组合版本的组间连接符（全角＋后带一个半角空格，对齐文档现行形态）
COMPOSITE_SEPARATOR = "＋ "


# ===========一、Git 操作封装与失败出口===========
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


# ===========二、版本节与标签解析===========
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


# ===========三、快照导出与工件产出===========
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
                            item: dict, version: str, version_number: str,
                            multi_package: bool = False) -> list:
    """执行打包命令工件：在快照目录运行命令并校验产出（单包另校验清单版本）。

    Args:
        repo: 目标仓库根目录路径（报错信息定位用）。
        snapshot_dir: 标签快照目录（命令工作目录）。
        artifacts_dir: 工件输出目录。
        item: command 类型工件配置（command 数组与 manifest 路径）。
        version: 发版标签（日志用）。
        version_number: 去前导 v 的版本号（单包模式清单 version 字段比对基准）。
        multi_package: 多包模式（install.packages 或 install.packages_source 存在）
            时为 True——manifest 仅作存在性锚，不校验清单版本等于标签版本
            （包版本独立于仓标签）。
    Returns:
        命令新增的工件文件路径列表。
    Raises:
        ReleasePublishError: 命令失败（附输出末尾）、没有产出新文件、清单缺失/
            非法或（单包模式）清单版本与标签不符时抛出。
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
    if multi_package:
        return created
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
    #   多包模式（packages 显式清单或 packages_source 目录发现，两者互斥）：
    #   manifest 仅作存在性锚，不校验清单版本等于标签版本（包版本独立于仓标签）
    multi_package = "packages" in config["install"] or "packages_source" in config["install"]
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
                                                   item, version, version_number,
                                                   multi_package=multi_package))
        elif artifact_type == "diffstat":
            out_path = artifacts_dir / f"{config['label']}-{version}-diffstat.txt"  # diffstat 文本
            stat_text = _git_raw(repo, "diff", "--stat", f"{prev_tag}..{version}")
            out_path.write_text(stat_text, encoding="utf-8", newline="")
            results.append(out_path)
    return results


# ===========四、文本准备与安装包名解析===========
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
        安装包文件名（如 aquilair-ontology-forge-0.6.2.zip）。
    """
    version_number = tag[1:] if tag.startswith("v") else tag  # 去 v 版本号
    return config["install"]["package_name_template"].replace(
        "{version_number}", version_number)


# ===========五、多包模式：组合版本与包清单读取===========
def composite_version(manifest_versions: dict, order: list) -> str:
    """按包顺序把 {包名: 版本} 分组合成组合版本文本（组内短名、组间全角＋）。

    分组规则：按 order 顺序扫描，版本相同的包合为一组（组序 = 版本首次出现序）；
    组内短名 = 包名第一个连字符前的段（fnb-inventory-analyst → fnb）；
    输出形如 v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）。

    Args:
        manifest_versions: {包名: 版本号}（各包清单里的 version 字段）。
        order: 包名顺序（install.packages 配置顺序）。
    Returns:
        组合版本文本。
    Raises:
        ReleasePublishError: 包名读不到版本或版本不是「数字.数字.数字」形态时抛出。
    """
    groups = []  # [(版本, [组内短名…])]，按版本首次出现序
    index_of = {}  # 版本 → 组下标（保持首次出现序）
    for name in order:
        version = manifest_versions.get(name)
        if not version or not PACKAGE_VERSION_PATTERN.fullmatch(version):
            raise _fail("组合版本",
                        f"包 {name} 的版本「{version!r}」不是非空「数字.数字.数字」形态")
        short = name.split("-", 1)[0]  # 组内短名：包名第一个连字符前的段
        if version in index_of:
            groups[index_of[version]][1].append(short)
        else:
            index_of[version] = len(groups)
            groups.append((version, [short]))
    return COMPOSITE_SEPARATOR.join(
        f"v{version}（{' / '.join(shorts)}）" for version, shorts in groups)


def read_manifest_versions_from_snapshot(snapshot_dir: Path, packages: list) -> dict:
    """从标签快照内读各包清单的 name 与 version（本次发版组合版本的数据源）。

    Args:
        snapshot_dir: 标签快照目录。
        packages: install.packages 多包配置列表。
    Returns:
        {包名: 版本号}（按 packages 配置顺序）。
    Raises:
        ReleasePublishError: 清单缺失、读取/解析失败、缺 name/version 字段
            或包名重复时抛出。
    """
    versions = {}  # {包名: 版本号}（dict 保序，顺序 = packages 配置顺序）
    for item in packages:
        manifest_path = snapshot_dir / item["manifest"]  # 快照内的包清单
        if not manifest_path.is_file():
            raise _fail("读包清单", f"包清单不存在：{item['manifest']}")
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            name, version = data["name"], data["version"]
        except (ValueError, OSError, KeyError) as exc:
            raise _fail("读包清单",
                        f"清单 {item['manifest']} 读取/解析失败或缺 name/version 字段：{exc}") from exc
        if name in versions:
            raise _fail("读包清单",
                        f"packages 配置里出现重复包名 {name}（清单 {item['manifest']}）")
        versions[name] = version
    return versions


def read_manifest_versions_from_tag(repo: Path, tag: str, packages: list) -> dict:
    """读指定发版标签内各包清单的 name 与 version（旧组合版本的数据源）。

    Args:
        repo: 目标仓库根目录路径。
        tag: 发版标签（如上一发版标签）。
        packages: install.packages 多包配置列表。
    Returns:
        {包名: 版本号}（按 packages 配置顺序）。
    Raises:
        ReleasePublishError: 标签内清单缺失、读取/解析失败、缺字段或包名重复时抛出。
    """
    versions = {}  # {包名: 版本号}
    for item in packages:
        try:
            content = _git(repo, "show", f"{tag}:{item['manifest']}")
        except subprocess.CalledProcessError as exc:
            raise _fail("读包清单",
                        f"git show {tag}:{item['manifest']} 失败（标签内可能无此清单）："
                        f"{exc.stderr}") from exc
        try:
            data = json.loads(content)
            name, version = data["name"], data["version"]
        except (ValueError, KeyError) as exc:
            raise _fail("读包清单",
                        f"标签 {tag} 清单 {item['manifest']} 解析失败或缺 name/version 字段：{exc}") from exc
        if name in versions:
            raise _fail("读包清单",
                        f"packages 配置里出现重复包名 {name}（清单 {item['manifest']}）")
        versions[name] = version
    return versions


def resolve_package_names(packages: list, manifest_versions: dict, order: list) -> dict:
    """按各包命名模板与其版本号格式化安装包文件名（多包模式）。

    Args:
        packages: install.packages 多包配置列表（与 order 一一对应）。
        manifest_versions: {包名: 版本号}。
        order: 包名顺序（packages 配置顺序）。
    Returns:
        {包名: 安装包文件名}。
    Raises:
        ReleasePublishError: order 里有包名不在 manifest_versions 中时抛出。
    """
    names = {}  # {包名: zip 文件名}
    for item, name in zip(packages, order):
        version = manifest_versions.get(name)
        if version is None:
            raise _fail("读包清单", f"包 {name} 不在清单版本集合里（配置与清单不一致）")
        names[name] = item["package_name_template"].replace("{version_number}", version)
    return names


# ===========六、发布前置校验===========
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
