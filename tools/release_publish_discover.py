"""包目录发现与有效顺序（install.packages_source 目录发现形态的发现层）。

用途：从包目录（workbuddy/experts-src 形态）发现专家包集合并给出有效顺序——
本次标签快照内发现（现集合）与上一发版标签树内发现（旧集合）分别推导；每个
子目录的根级 plugin.json 必须可解析、有 name 且等于目录名、version 为非空
「数字.数字.数字」，任何缺失/缺字段/名字不一致一律报错指名（不静默跳过）。
另含发现形态的清单版本读取、安装包名模板渲染与内容格人设（displayName.zh·
profession.zh）读取。所有失败统一抛 ReleasePublishError（经 release_publish_
sources 的 _fail 构造）；本模块不含文档同步步骤与主流程编排。

主要 Input：包目录路径（source_dir，快照内绝对路径或标签内仓库相对路径）、
有效顺序配置（order，可选）、仓库根（repo）与发版标签（tag）、
{包名: 清单仓库相对路径}（人设读取）。
主要 Output：发现包名列表（有效顺序）、{包名: 版本}、{包名: zip 文件名}、
{包名: 「显示名·职称」}；失败抛 ReleasePublishError。
"""

import json
from pathlib import Path

from release_publish_sources import (
    PACKAGE_VERSION_PATTERN,
    _fail,
    _git,
)

# MANIFEST_FILENAME：包清单文件名（固定在包目录根级）
MANIFEST_FILENAME = "plugin.json"
# PROFILE_SEPARATOR：人设两段的连接符（显示名·职称）
PROFILE_SEPARATOR = "·"


# ===========一、清单读取与有效顺序===========
def _read_expert_manifest(manifest_path: Path, expected_name: str, where: str) -> str:
    """读单个包清单并校验：可解析、有 name 等于目录名、version 形态合法。

    Args:
        manifest_path: 清单文件路径（快照内绝对路径）。
        expected_name: 期望的包名（目录名，name 必须与之相等）。
        where: 报错定位描述（含包名与清单路径）。
    Returns:
        清单里的 version 字段值。
    Raises:
        ReleasePublishError: 清单缺失、读取/解析失败、缺 name/version 字段、
            name 与目录名不一致或版本形态非法时抛出。
    """
    if not manifest_path.is_file():
        raise _fail("发现包目录", f"{where}：包清单不存在（{MANIFEST_FILENAME}）")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        name, version = data["name"], data["version"]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise _fail("发现包目录", f"{where}：清单读取/解析失败或缺 name/version 字段：{exc}") from exc
    if name != expected_name:
        raise _fail("发现包目录", f"{where}：清单 name={name!r} 与目录名 {expected_name!r} 不一致")
    if not isinstance(version, str) or not PACKAGE_VERSION_PATTERN.fullmatch(version):
        raise _fail("发现包目录",
                    f"{where}：version「{version!r}」不是非空「数字.数字.数字」形态")
    return version


def ordered_by(names: list, order: list | None) -> list:
    """宽松排序：order 中出现的名字按 order 序在前，未列入的按字母序追加。

    Args:
        names: 待排序的名字集合（如旧集合发现名——order 里的新包不在其中属正常）。
        order: 有效顺序配置；None / 空表 = 全部按字母序。
    Returns:
        排序后的名字列表。
    """
    if not order:
        return sorted(names)
    ordered = [name for name in order if name in set(names)]  # order 序在前（缺者跳过）
    rest = sorted(set(names) - set(ordered))  # 未列入 order 的按字母序
    return ordered + rest


def effective_order(discovered: list, order: list | None) -> list:
    """现集合的有效顺序：order 序优先 + 未列入的字母序；order 必须全部能被发现。

    Args:
        discovered: 本次发现的全部包名。
        order: 有效顺序配置（可选）。
    Returns:
        有效顺序的包名列表。
    Raises:
        ReleasePublishError: order 含未被发现的名字时抛出（指名缺失包）。
    """
    if order:
        missing = [name for name in order if name not in set(discovered)]
        if missing:
            raise _fail("发现包目录",
                        f"order 里的包未被发现（包目录缺失或清单非法）：{'、'.join(missing)}"
                        f"（发现集合: {'、'.join(sorted(discovered))}）")
    return ordered_by(discovered, order)


# ===========二、快照内与标签内发现===========
def discover_packages(source_dir: Path, order: list | None = None) -> list[str]:
    """在快照包目录内发现专家包：每个含合法清单的子目录名，按有效顺序返回。

    Args:
        source_dir: 包目录路径（本次标签快照内，运行时必须存在）。
        order: 有效顺序配置（可选；须全部能被发现，否则报错）。
    Returns:
        发现包名列表（有效顺序：order 序优先 + 未列入的字母序）。
    Raises:
        ReleasePublishError: 目录不存在、没有任何子目录、任一子目录清单缺失/
            缺字段/name 不一致/版本非法或 order 含未发现名时抛出。
    """
    if not source_dir.is_dir():
        raise _fail("发现包目录", f"包目录不存在：{source_dir}")
    sub_dirs = sorted(path for path in source_dir.iterdir() if path.is_dir())  # 字母序遍历保证报错确定
    if not sub_dirs:
        raise _fail("发现包目录", f"包目录下没有发现任何包子目录：{source_dir}")
    discovered = []  # 发现包名累积（字母序）
    for sub_dir in sub_dirs:
        where = f"包目录 {sub_dir.name}（{sub_dir / MANIFEST_FILENAME}）"  # 报错定位描述
        _read_expert_manifest(sub_dir / MANIFEST_FILENAME, sub_dir.name, where)
        discovered.append(sub_dir.name)
    return effective_order(discovered, order)


def discover_packages_from_tag(repo: Path, tag: str, source_dir: str,
                               order: list | None = None) -> list[str]:
    """在指定发版标签树内做同样的包发现（旧集合），按旧有效顺序返回。

    Args:
        repo: 目标仓库根目录路径。
        tag: 发版标签（如上一发版标签）。
        source_dir: 包目录的仓库相对路径（posix 形态）。
        order: 有效顺序配置（可选；宽松应用——order 里只存在本次的新包时不算错误）。
    Returns:
        标签内发现包名列表（order 序优先 + 未列入的字母序）。
    Raises:
        ReleasePublishError: 标签内无此目录、git 调用失败、无子目录或清单缺失/非法时抛出。
    """
    try:
        listing = _git(repo, "ls-tree", f"{tag}:{source_dir}")  # 目录条目清单（type tree 为子目录）
    except Exception as exc:
        raise _fail("发现包目录",
                    f"git ls-tree {tag}:{source_dir} 失败（标签内可能无此包目录）：{exc}") from exc
    sub_dirs = []
    for line in listing.splitlines():
        meta, _, name = line.partition("\t")  # 行形如「040000 tree <sha>\t<目录名>」
        parts = meta.split()
        if len(parts) >= 2 and parts[1] == "tree":
            sub_dirs.append(name)
    if not sub_dirs:
        raise _fail("发现包目录", f"标签 {tag} 里包目录 {source_dir} 不存在或没有任何包子目录")
    discovered = []  # 发现包名累积（字母序）
    for name in sorted(sub_dirs):
        where = f"标签 {tag} 包目录 {name}（{source_dir}/{name}/{MANIFEST_FILENAME}）"
        try:
            content = _git(repo, "show", f"{tag}:{source_dir}/{name}/{MANIFEST_FILENAME}")
        except Exception as exc:  # 标签内无此清单 = 清单缺失，统一转报错（不静默跳过）
            raise _fail("发现包目录", f"{where}：包清单不存在（git show 失败：{exc}）") from exc
        _read_expert_manifest_text(content, name, where)  # 旧集合发现阶段只需校验合法性
        discovered.append(name)
    return ordered_by(discovered, order)


def _read_expert_manifest_text(content: str, expected_name: str, where: str) -> str:
    """按 _read_expert_manifest 的同一套规则校验清单文本（标签内 git show 形态）。

    Args:
        content: git show 输出的清单原文。
        expected_name: 期望包名（目录名）。
        where: 报错定位描述（含标签与清单路径）。
    Returns:
        清单里的 version 字段值。
    Raises:
        ReleasePublishError: 解析失败、缺字段、name 不一致或版本非法时抛出。
    """
    try:
        data = json.loads(content)
        name, version = data["name"], data["version"]
    except (ValueError, KeyError, TypeError) as exc:
        raise _fail("发现包目录", f"{where}：清单解析失败或缺 name/version 字段：{exc}") from exc
    if name != expected_name:
        raise _fail("发现包目录", f"{where}：清单 name={name!r} 与目录名 {expected_name!r} 不一致")
    if not isinstance(version, str) or not PACKAGE_VERSION_PATTERN.fullmatch(version):
        raise _fail("发现包目录",
                    f"{where}：version「{version!r}」不是非空「数字.数字.数字」形态")
    return version


# ===========三、发现形态的版本、包名与人设读取===========
def read_source_versions_snapshot(snapshot_dir: Path, source_dir: str, names: list) -> dict:
    """从快照读发现集合各包清单版本（现集合组合版本的数据源）。

    Args:
        snapshot_dir: 标签快照目录。
        source_dir: 包目录的仓库相对路径。
        names: 发现包名列表（有效顺序）。
    Returns:
        {包名: 版本号}（按 names 顺序）。
    Raises:
        ReleasePublishError: 任一清单缺失或非法时抛出。
    """
    versions = {}  # {包名: 版本号}（dict 保序）
    for name in names:
        manifest_path = snapshot_dir / source_dir / name / MANIFEST_FILENAME
        versions[name] = _read_expert_manifest(
            manifest_path, name, f"包目录 {name}（{manifest_path}）")
    return versions


def read_source_versions_tag(repo: Path, tag: str, source_dir: str, names: list) -> dict:
    """从指定发版标签读发现集合各包清单版本（旧集合组合版本的数据源）。

    Args:
        repo: 目标仓库根目录路径。
        tag: 发版标签（如上一发版标签）。
        source_dir: 包目录的仓库相对路径。
        names: 标签内发现包名列表。
    Returns:
        {包名: 版本号}（按 names 顺序）。
    Raises:
        ReleasePublishError: 任一清单缺失、读取/解析失败或非法时抛出。
    """
    versions = {}  # {包名: 版本号}
    for name in names:
        rel_path = f"{source_dir}/{name}/{MANIFEST_FILENAME}"  # posix 相对路径（git show 用）
        try:
            content = _git(repo, "show", f"{tag}:{rel_path}")
        except Exception as exc:
            raise _fail("发现包目录",
                        f"标签 {tag} 清单 {rel_path} 读取失败：{exc}") from exc
        where = f"标签 {tag} 包目录 {name}（{rel_path}）"
        versions[name] = _read_expert_manifest_text(content, name, where)
    return versions


def resolve_source_zip_name(name_template: str, package_name: str, version: str) -> str:
    """用发现形态命名模板渲染安装包文件名（{package_name} 与 {version_number}）。

    Args:
        name_template: packages_source.name_template 配置值。
        package_name: 包名（目录名）。
        version: 该包清单版本号。
    Returns:
        安装包文件名。
    """
    return (name_template.replace("{package_name}", package_name)
            .replace("{version_number}", version))


def read_manifest_profiles(snapshot_dir: Path, manifest_paths: dict) -> dict:
    """读各包清单的「displayName.zh·profession.zh」（profile_template 渲染数据源）。

    Args:
        snapshot_dir: 标签快照目录。
        manifest_paths: {包名: 清单仓库相对路径}（显式形态取 packages 项 manifest，
            发现形态取 dir/<包名>/plugin.json）。
    Returns:
        {包名: "显示名·职称"}（按 manifest_paths 键顺序）。
    Raises:
        ReleasePublishError: 清单缺失/解析失败、displayName 或 profession 缺失、
            非对象或 zh 字段缺失/非字符串时抛出（指名包与字段）。
    """
    profiles = {}  # {包名: 人设文本}
    for name, rel_path in manifest_paths.items():
        manifest_path = snapshot_dir / rel_path  # 快照内清单路径
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise _fail("读包人设", f"清单 {rel_path}（包 {name}）读取/解析失败：{exc}") from exc
        profile = []  # [显示名, 职称]（逐段校验）
        for field in ("displayName", "profession"):
            block = data.get(field)  # 字段对象（须含非空 zh）
            if not isinstance(block, dict) or not isinstance(block.get("zh"), str) \
                    or not block["zh"].strip():
                raise _fail("读包人设",
                            f"清单 {rel_path}（包 {name}）的 {field}.zh 缺失或不是非空字符串")
            profile.append(block["zh"].strip())
        profiles[name] = PROFILE_SEPARATOR.join(profile)
    return profiles
