"""包目录发现与有效顺序（install.packages_source 目录发现形态的发现层）。

用途：从包目录发现专家包集合并给出有效顺序——本次标签快照内发现（现集合）与
上一发版标签树内发现（旧集合）分别推导。现行布局规则：每包占一个子目录，清单在
<包>/.codebuddy-plugin/plugin.json（与本体仓、技能工厂仓一致）；dir 允许取 "."
表示仓库根。标签内发现支持旧布局迁移声明（legacy_before）：版本早于其 tag 的
发版标签按声明的旧包目录与旧清单位置（<旧包目录>/<包>/<manifest>）解析，否则按
现行布局；快照内发现（本次发版）恒用现行布局。子目录分类：以 . 开头的隐藏目录
忽略；列在 non_package_dirs 的目录忽略（不打包、不要求清单）；其余子目录的清单
必须可解析、有 name 且等于目录名、version 为非空「数字.数字.数字」，任何缺失/
缺字段/名字不一致一律报错指名（不静默跳过）；non_package_dirs 登记了 dir 下
不存在的目录名时报错指名（防拼错）。另含发现形态的清单版本读取、安装包名模板
渲染与内容格人设（displayName.zh·profession.zh）读取。所有失败统一抛
ReleasePublishError（经 release_publish_sources 的 _fail 构造）；本模块不含
文档同步步骤与主流程编排。

主要 Input：包目录路径（source_dir，快照内绝对路径或标签内仓库相对路径，允许
"."）、有效顺序配置（order，可选）、登记不打包目录名（non_package_dirs，可选）、
旧布局迁移声明（legacy_before，可选：{tag, dir, manifest}）、仓库根（repo）与
发版标签（tag）。
主要 Output：发现包名列表（有效顺序）、{包名: 版本}、清单仓库相对路径、
{包名: zip 文件名}；失败抛 ReleasePublishError。
"""

import json
from pathlib import Path

from release_publish_sources import (
    PACKAGE_VERSION_PATTERN,
    _fail,
    _git,
)

# MANIFEST_SUBDIR：包清单所在子目录名（WorkBuddy 专家卡清单位置）
MANIFEST_SUBDIR = ".codebuddy-plugin"
# MANIFEST_FILENAME：包清单文件名（固定在包目录的 MANIFEST_SUBDIR 子目录下）
MANIFEST_FILENAME = "plugin.json"
# MANIFEST_REL：清单相对包目录的 posix 路径（快照/标签内读取共用）
MANIFEST_REL = f"{MANIFEST_SUBDIR}/{MANIFEST_FILENAME}"
# PROFILE_SEPARATOR：人设两段的连接符（显示名·职称）
PROFILE_SEPARATOR = "·"


# ===========一、路径拼接与清单读取===========
def dir_rel_path(source_dir: str, *parts: str) -> str:
    """把包目录配置（dir，允许 "." 表仓库根）与部件拼成 posix 相对路径。

    Args:
        source_dir: packages_source.dir 配置值（"." 表示仓库根；反斜杠自动转正斜杠）。
        *parts: 依次拼接的路径部件（如包名、清单相对路径）。
    Returns:
        不带冗余 "./" 前缀的 posix 相对路径（git show / 快照内 Path 拼接共用）。
    """
    segments = [segment for segment in source_dir.replace("\\", "/").split("/")
                if segment and segment != "."]  # 去掉 "." 段与空段（防 ".//" 形态）
    return "/".join(segments + list(parts))


def manifest_rel_path(source_dir: str, name: str) -> str:
    """拼包清单的仓库相对路径（<dir>/<包名>/.codebuddy-plugin/plugin.json）。

    Args:
        source_dir: packages_source.dir 配置值（允许 "." 表仓库根）。
        name: 包名（目录名）。
    Returns:
        清单的仓库相对路径（posix 形态）。
    """
    return dir_rel_path(source_dir, name, MANIFEST_REL)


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
        raise _fail("发现包目录", f"{where}：包清单不存在（{MANIFEST_REL}）")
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


def _check_registered_dirs(registered: set, visible_names: set, where_prefix: str) -> None:
    """校验 non_package_dirs 登记名都指向包目录下真实存在的子目录（防拼错）。

    Args:
        registered: 登记不打包的目录名集合。
        visible_names: 包目录下可见（非隐藏）子目录名集合。
        where_prefix: 报错定位前缀（区分快照内与标签内发现）。
    Raises:
        ReleasePublishError: 存在登记名不在可见子目录集合中时抛出（指名全部拼错项）。
    """
    missing = sorted(registered - visible_names)  # 登记了不存在（或是文件/隐藏目录）的名字
    if missing:
        raise _fail("发现包目录",
                    f"{where_prefix}：non_package_dirs 登记的目录在包目录下不存在"
                    f"（疑似拼错）：{'、'.join(missing)}"
                    f"（包目录下可见子目录: {'、'.join(sorted(visible_names))}）")


# ===========二、有效顺序===========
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


# ===========三、旧布局判定与快照内、标签内发现===========
def _parse_version_tag(version_tag: str) -> tuple:
    """把发版标签或版本号（允许 v 前缀）解析为 x.y.z 整数元组（供元组比较）。

    Args:
        version_tag: 发版标签（如 v0.7.3）或裸版本号（如 0.7.3）。
    Returns:
        (主版本, 次版本, 修订号) 整数元组。
    Raises:
        ValueError: 形态不是 x.y.z（解析不出三个整数段）时抛出。
    """
    body = version_tag[1:] if version_tag.startswith("v") else version_tag  # 去掉可选 v 前缀
    major, minor, patch = body.split(".")
    return (int(major), int(minor), int(patch))


def tag_uses_legacy_layout(tag: str, legacy_before: dict | None) -> bool:
    """判断发版标签是否适用旧布局：标签版本早于 legacy_before.tag 时适用。

    Args:
        tag: 发版标签（v 前缀 x.y.z 形态）。
        legacy_before: legacy_before 迁移声明（{tag, dir, manifest}）；None / 空
            表示未配置，恒用现行布局。
    Returns:
        True = 该标签版本早于分界标签，包集合按旧布局解析；False = 按现行布局。
    Raises:
        ReleasePublishError: 标签或分界标签形态不是 x.y.z（无法做元组比较）时抛出。
    """
    if not legacy_before:
        return False
    try:
        return _parse_version_tag(tag) < _parse_version_tag(legacy_before["tag"])
    except (ValueError, AttributeError) as exc:
        raise _fail("发现包目录",
                    f"发版标签「{tag}」或迁移声明分界「{legacy_before.get('tag')}」"
                    f"不是 x.y.z 形态，无法比较是否早于旧布局分界：{exc}") from exc


def _tag_layout_args(tag: str, source_dir: str,
                     legacy_before: dict | None) -> tuple:
    """按标签是否适用旧布局，返回该标签内发现用的包目录与清单位置。

    Args:
        tag: 发版标签。
        source_dir: 现行布局的包目录配置（packages_source.dir，允许 "."）。
        legacy_before: 迁移声明（可选）。
    Returns:
        (dir_cfg, manifest_rel) 二元组——dir_cfg 为该标签的包目录仓库相对配置；
        manifest_rel 为清单相对包目录的 posix 路径（现行布局恒为
        .codebuddy-plugin/plugin.json，旧布局取迁移声明的 manifest）。
    """
    if tag_uses_legacy_layout(tag, legacy_before):
        # 旧布局：包目录与清单相对路径都取迁移声明（反斜杠统一转正斜杠）
        return (legacy_before["dir"].replace("\\", "/"),
                legacy_before["manifest"].replace("\\", "/"))
    return source_dir, MANIFEST_REL  # 现行布局（含未配置迁移声明的全部情形）


def discover_packages(source_dir: Path, order: list | None = None,
                      non_package_dirs: list | None = None) -> list[str]:
    """在包目录内发现专家包（每包一个子目录，清单在 <包>/.codebuddy-plugin/）。

    子目录分类：以 . 开头的隐藏目录忽略；列在 non_package_dirs 的目录忽略（不
    打包、不要求清单）；其余子目录必须有合法清单，否则报错指名。dir 取 "." 时
    source_dir 即仓库根（Path 拼接会折叠 "." 段）。

    Args:
        source_dir: 包目录路径（本次标签快照内，运行时必须存在；dir="." 时为快照根）。
        order: 有效顺序配置（可选；须全部能被发现，否则报错）。
        non_package_dirs: 登记不打包的目录名（可选；登记不存在的名字报错防拼错）。
    Returns:
        发现包名列表（有效顺序：order 序优先 + 未列入的字母序）。
    Raises:
        ReleasePublishError: 目录不存在、没有任何子目录、登记目录名不存在、
            任一待打包子目录清单缺失/缺字段/name 不一致/版本非法或 order 含
            未发现名时抛出。
    """
    if not source_dir.is_dir():
        raise _fail("发现包目录", f"包目录不存在：{source_dir}")
    registered = set(non_package_dirs or [])  # 登记不打包的目录名集合
    sub_dirs = sorted(path for path in source_dir.iterdir()
                      if path.is_dir() and not path.name.startswith("."))  # 隐藏目录忽略；字母序保证报错确定
    if not sub_dirs:
        raise _fail("发现包目录", f"包目录下没有发现任何包子目录：{source_dir}")
    _check_registered_dirs(registered, {path.name for path in sub_dirs}, f"包目录 {source_dir}")
    discovered = []  # 发现包名累积（字母序）
    for sub_dir in sub_dirs:
        if sub_dir.name in registered:  # 登记目录不打包：忽略（不要求清单，杂项不进发现集合）
            continue
        manifest_path = sub_dir / MANIFEST_SUBDIR / MANIFEST_FILENAME
        where = f"包目录 {sub_dir.name}（{manifest_path}）"  # 报错定位描述
        _read_expert_manifest(manifest_path, sub_dir.name, where)
        discovered.append(sub_dir.name)
    return effective_order(discovered, order)


def discover_packages_from_tag(repo: Path, tag: str, source_dir: str,
                               order: list | None = None,
                               non_package_dirs: list | None = None,
                               legacy_before: dict | None = None) -> list[str]:
    """在指定发版标签树内做同样的包发现（旧集合），按旧有效顺序返回。

    标签内用 git ls-tree 列目录（dir="." 时 ls-tree <标签> 列根）、git show 读清单；
    隐藏目录与登记目录的忽略规则与快照内发现一致。标签版本早于 legacy_before.tag
    时按迁移声明的旧包目录与旧清单位置发现（<旧包目录>/<包>/<manifest>），否则按
    现行布局（source_dir 与 .codebuddy-plugin/plugin.json）。每个非隐藏且未登记的
    子目录必须有合法清单，缺失即报错指名；order 宽松应用（order 里的新包不在旧
    集合不算错误）。

    Args:
        repo: 目标仓库根目录路径。
        tag: 发版标签（如上一发版标签）。
        source_dir: 现行布局的包目录仓库相对路径（posix 形态；"." 表示仓库根）。
        order: 有效顺序配置（可选；宽松应用——order 里只存在本次的新包时不算错误）。
        non_package_dirs: 登记不打包的目录名（可选；登记不存在的名字报错防拼错；仅适用
            现行布局——标签走 legacy_before 旧布局时忽略登记，旧包目录下的杂目录按缺清单报错）。
        legacy_before: 旧布局迁移声明（可选；早于其 tag 的发版标签按旧布局解析）。
    Returns:
        标签内发现包名列表（order 序优先 + 未列入的字母序）。
    Raises:
        ReleasePublishError: 标签内无此目录、git 调用失败、无子目录、登记目录名
            不存在、清单缺失/非法或标签形态无法与分界比较时抛出。
    """
    dir_cfg, manifest_rel = _tag_layout_args(tag, source_dir, legacy_before)  # 该标签实际用的目录与清单位置
    if tag_uses_legacy_layout(tag, legacy_before):
        # 登记目录（non_package_dirs）只属于现行布局的包目录（业务仓：两个纯 ZCode 插件
        # 与专家包同层）；旧布局的包目录（workbuddy/experts-src）下只有专家包，登记不适用。
        # 旧布局下若混入杂目录，按「缺清单即报错」纪律自然拦截，不静默跳过。
        non_package_dirs = None
    rel_dir = dir_rel_path(dir_cfg)  # "." → 空串（仓库根）
    ls_args = (f"{tag}:{rel_dir}",) if rel_dir else (tag,)  # dir="." 时 ls-tree <标签> 列根（<标签>:. 语法本机 git 不支持）
    try:
        listing = _git(repo, "ls-tree", *ls_args)
    except Exception as exc:
        raise _fail("发现包目录",
                    f"git ls-tree {tag}:{dir_cfg} 失败（标签内可能无此包目录）：{exc}") from exc
    sub_dirs = []
    for line in listing.splitlines():
        meta, _, name = line.partition("\t")  # 行形如「040000 tree <sha>\t<目录名>」
        parts = meta.split()
        if len(parts) >= 2 and parts[1] == "tree" and not name.startswith("."):
            sub_dirs.append(name)  # 只取子目录条目；隐藏目录（. 开头）忽略
    if not sub_dirs:
        raise _fail("发现包目录", f"标签 {tag} 里包目录 {dir_cfg} 不存在或没有任何包子目录")
    _check_registered_dirs(set(non_package_dirs or []), set(sub_dirs), f"标签 {tag} 包目录 {dir_cfg}")
    registered = set(non_package_dirs or [])
    discovered = []  # 发现包名累积（字母序）
    for name in sorted(sub_dirs):
        if name in registered:  # 登记目录不打包：忽略（不要求清单）
            continue
        rel_manifest = dir_rel_path(dir_cfg, name, manifest_rel)  # 清单仓库相对路径（posix）
        where = f"标签 {tag} 包目录 {name}（{rel_manifest}）"
        try:
            content = _git(repo, "show", f"{tag}:{rel_manifest}")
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


# ===========四、发现形态的版本、包名与人设读取===========
def read_source_versions_snapshot(snapshot_dir: Path, source_dir: str, names: list) -> dict:
    """从快照读发现集合各包清单版本（现集合组合版本的数据源）。

    Args:
        snapshot_dir: 标签快照目录。
        source_dir: 包目录的仓库相对路径（允许 "." 表快照根）。
        names: 发现包名列表（有效顺序）。
    Returns:
        {包名: 版本号}（按 names 顺序）。
    Raises:
        ReleasePublishError: 任一清单缺失或非法时抛出。
    """
    versions = {}  # {包名: 版本号}（dict 保序）
    for name in names:
        rel_path = manifest_rel_path(source_dir, name)
        manifest_path = snapshot_dir / rel_path
        versions[name] = _read_expert_manifest(
            manifest_path, name, f"包目录 {name}（{manifest_path}）")
    return versions


def read_source_versions_tag(repo: Path, tag: str, source_dir: str, names: list,
                             legacy_before: dict | None = None) -> dict:
    """从指定发版标签读发现集合各包清单版本（旧集合组合版本的数据源）。

    标签版本早于 legacy_before.tag 时按迁移声明的旧布局读清单
    （<旧包目录>/<包>/<manifest>），否则按现行布局（<dir>/<包>/.codebuddy-plugin/
    plugin.json）。

    Args:
        repo: 目标仓库根目录路径。
        tag: 发版标签（如上一发版标签）。
        source_dir: 现行布局的包目录仓库相对路径（允许 "." 表仓库根）。
        names: 标签内发现包名列表。
        legacy_before: 旧布局迁移声明（可选；早于其 tag 的发版标签按旧布局读取）。
    Returns:
        {包名: 版本号}（按 names 顺序）。
    Raises:
        ReleasePublishError: 任一清单缺失、读取/解析失败、非法或标签形态无法与
            分界比较时抛出。
    """
    dir_cfg, manifest_rel = _tag_layout_args(tag, source_dir, legacy_before)  # 该标签实际用的目录与清单位置
    versions = {}  # {包名: 版本号}
    for name in names:
        rel_path = dir_rel_path(dir_cfg, name, manifest_rel)  # 清单仓库相对路径（posix，git show 用）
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
            发现形态取 <dir>/<包名>/.codebuddy-plugin/plugin.json）。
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
