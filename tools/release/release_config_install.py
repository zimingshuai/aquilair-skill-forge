"""install 安装段的模式分支校验（单包 / 多包显式清单 / 多包目录发现）。

用途：承载 release_config 完整形态里 install 段的模式专属校验——三种安装包模式
（单包默认形态、install.packages 显式清单形态、install.packages_source 目录发现
形态）两两互斥；各模式结构逐项校验（显式清单每项 manifest 与命名模板、发现形态
dir/name_template/order、profile 三键互斥与必填、可选 attachment_group_heading）；
报错一律 ReleaseConfigError 中文指名。由 release_config._check_full_form 在通用
键检查之后调用；本模块不解析 JSON、不做加载（见 release_config.py）。

主要 Input：install 配置对象（已过 _check_object 结构校验）与配置文件路径。
主要 Output：None（全部通过时静默）；任何问题抛 ReleaseConfigError。
"""

from pathlib import Path

from release_config import ReleaseConfigError, _nonempty_str

# INSTALL_MULTI_FORBIDDEN：多包模式（packages 或 packages_source）下禁止出现的单包专属键
INSTALL_MULTI_FORBIDDEN = ("package_name_template", "install_step_prefix")
# PACKAGE_ITEM_KEYS：多包显式清单 packages 每项的合法键全集（两键齐全、无未知键）
PACKAGE_ITEM_KEYS = {"manifest", "package_name_template"}
# SOURCE_REQUIRED_KEYS / SOURCE_OPTIONAL_KEYS：packages_source 的必填与可选键
SOURCE_REQUIRED_KEYS = {"dir", "name_template"}
SOURCE_OPTIONAL_KEYS = {"order"}
# SOLO_FORBIDDEN_KEYS：单包模式下禁止出现的多包专属键（packages 已被分支条件排除）
SOLO_FORBIDDEN_KEYS = ("packages_source", "attachment_group_heading", "profile_template")
# PROFILE_LEAD_BODY：固定介绍两键（profile_template 存在时必须缺席，否则必填）
PROFILE_LEAD_BODY = ("profile_lead", "profile_body")


# ===========一、多包显式清单校验===========
def _check_packages(packages, path: Path) -> list:
    """校验 install.packages 多包清单：非空对象数组、每项两键齐全且模板含版本占位符。

    Args:
        packages: packages 配置原始值。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的多包清单列表（原样）。
    Raises:
        ReleaseConfigError: 不是非空数组、项不是对象、缺 manifest/package_name_template、
            含未知键、值为非法字符串或模板缺 {version_number} 时抛出。
    """
    if not isinstance(packages, list) or not packages:
        raise ReleaseConfigError(
            f"{path} 的 install.packages 必须是非空对象数组（实为 {type(packages).__name__}）")
    for index, item in enumerate(packages):
        where = f"install.packages[{index}]"  # 报错用的路径段（含数组下标）
        if not isinstance(item, dict):
            raise ReleaseConfigError(f"{path} 的 {where} 必须是 JSON 对象（实为 {type(item).__name__}）")
        missing = sorted(PACKAGE_ITEM_KEYS - set(item))
        if missing:
            raise ReleaseConfigError(f"{path} 的 {where} 缺少必填键：{'、'.join(missing)}")
        unknown = sorted(set(item) - PACKAGE_ITEM_KEYS)
        if unknown:
            raise ReleaseConfigError(
                f"{path} 的 {where} 存在不属于多包清单的键：{'、'.join(unknown)}"
                f"（允许的键: {'、'.join(sorted(PACKAGE_ITEM_KEYS))}）")
        _nonempty_str(item["manifest"], f"{where}.manifest", path)
        template = _nonempty_str(item["package_name_template"],
                                 f"{where}.package_name_template", path)
        if "{version_number}" not in template:
            raise ReleaseConfigError(
                f"{path} 的 {where}.package_name_template 必须含 {{version_number}}")
    return packages


# ===========二、多包目录发现形态校验===========
def _check_packages_source(source, path: Path) -> dict:
    """校验 install.packages_source 目录发现形态：dir/name_template 必填、order 可选。

    Args:
        source: packages_source 配置原始值。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的发现形态配置字典（原样）。
    Raises:
        ReleaseConfigError: 不是对象、缺必填键、含未知键、值非法、命名模板缺
            {package_name} 或 {version_number}、order 不是非空无重复字符串数组时抛出。
    """
    if not isinstance(source, dict):
        raise ReleaseConfigError(
            f"{path} 的 install.packages_source 必须是 JSON 对象（实为 {type(source).__name__}）")
    missing = sorted(SOURCE_REQUIRED_KEYS - set(source))
    if missing:
        raise ReleaseConfigError(f"{path} 的 install.packages_source 缺少必填键：{'、'.join(missing)}")
    unknown = sorted(set(source) - SOURCE_REQUIRED_KEYS - SOURCE_OPTIONAL_KEYS)
    if unknown:
        raise ReleaseConfigError(
            f"{path} 的 install.packages_source 存在未知的键：{'、'.join(unknown)}"
            f"（允许的键: {'、'.join(sorted(SOURCE_REQUIRED_KEYS | SOURCE_OPTIONAL_KEYS))}）")
    _nonempty_str(source["dir"], "install.packages_source.dir", path)
    template = _nonempty_str(source["name_template"], "install.packages_source.name_template", path)
    for placeholder in ("{package_name}", "{version_number}"):
        if placeholder not in template:
            raise ReleaseConfigError(
                f"{path} 的 install.packages_source.name_template 必须含 {placeholder}")
    if "order" in source:  # 可选键：非空字符串数组、无重复、项不含首尾空白
        order = source["order"]
        if not isinstance(order, list) or not order:
            raise ReleaseConfigError(
                f"{path} 的 install.packages_source.order 必须是非空字符串数组（实为 {order!r}）")
        seen: set = set()
        for index, name in enumerate(order):
            item = _nonempty_str(name, f"install.packages_source.order[{index}]", path)
            if item in seen:
                raise ReleaseConfigError(
                    f"{path} 的 install.packages_source.order 存在重复项：{item}")
            seen.add(item)
    return source


# ===========三、profile 三键与模式分支===========
def _check_profile_template(template, path: Path) -> str:
    """校验 profile_template：非空字符串、必含 {experts} 且无其他花括号。

    Args:
        template: profile_template 配置原始值。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的模板原值。
    Raises:
        ReleaseConfigError: 非法字符串、缺 {experts} 或含其他花括号时抛出。
    """
    template = _nonempty_str(template, "install.profile_template", path)
    if "{experts}" not in template:
        raise ReleaseConfigError(f"{path} 的 install.profile_template 必须含 {{experts}}")
    rest = template.replace("{experts}", "")  # 去掉合法占位符后不允许再有花括号
    if "{" in rest or "}" in rest:
        raise ReleaseConfigError(
            f"{path} 的 install.profile_template 除 {{experts}} 外不得有其他花括号")
    return template


def _require_lead_body(install: dict, path: Path) -> None:
    """校验固定介绍两键 profile_lead / profile_body 必填（未配置 profile_template 时）。

    Args:
        install: install 配置对象。
        path: 配置文件路径（报错消息前缀）。
    Raises:
        ReleaseConfigError: 两键缺失或值非法时抛出。
    """
    missing = sorted(set(PROFILE_LEAD_BODY) - set(install))
    if missing:
        raise ReleaseConfigError(f"{path} 的 install 缺少必填键：{'、'.join(missing)}")
    for str_key in PROFILE_LEAD_BODY:
        _nonempty_str(install[str_key], f"install.{str_key}", path)


def check_install_mode(install: dict, path: Path) -> None:
    """install 段模式分支校验（三种安装包模式互斥，逐模式校验专属键）。

    Args:
        install: install 配置对象（已过 _check_object 通用结构校验）。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        None（全部通过时静默）。
    Raises:
        ReleaseConfigError: packages 与 packages_source 同时出现、多包模式含单包
            专属键、单包模式缺单包键或含多包专属键、packages_source 结构非法、
            profile_template 与 profile_lead/profile_body 并存或缺一、可选键值非法时抛出。
    """
    #   1. 互斥判定：显式清单与目录发现不得同时出现（报错指名两个键）
    if "packages" in install and "packages_source" in install:
        raise ReleaseConfigError(
            f"{path} 的 install 同时配置了 packages 与 packages_source（两种多包形态互斥，"
            f"只能二选一）")
    is_multi = "packages" in install or "packages_source" in install  # 是否多包模式
    #   2. 多包模式：单包专属键禁止；逐形态结构校验
    if is_multi:
        forbidden = sorted(set(INSTALL_MULTI_FORBIDDEN) & set(install))
        if forbidden:
            raise ReleaseConfigError(
                f"{path} 的 install 配置了多包模式，单包专属键不得再出现：{'、'.join(forbidden)}")
        if "packages" in install:
            _check_packages(install["packages"], path)
        else:
            _check_packages_source(install["packages_source"], path)
        if "attachment_group_heading" in install:  # 多包可选键：B6 兜底锚点分组标题
            _nonempty_str(install["attachment_group_heading"],
                          "install.attachment_group_heading", path)
        #   3. profile 三键：profile_template 存在时 lead/body 必须缺席；否则两键必填
        if "profile_template" in install:
            coexist = sorted(set(PROFILE_LEAD_BODY) & set(install))
            if coexist:
                raise ReleaseConfigError(
                    f"{path} 的 install 配置了 profile_template，固定介绍键不得再出现："
                    f"{'、'.join(coexist)}")
            _check_profile_template(install["profile_template"], path)
        else:
            _require_lead_body(install, path)
        return
    #   4. 单包模式：单包两键必填且模板含占位符；多包专属键不得出现
    missing_solo = sorted(set(INSTALL_MULTI_FORBIDDEN) - set(install))
    if missing_solo:
        raise ReleaseConfigError(f"{path} 的 install 缺少必填键：{'、'.join(missing_solo)}")
    for str_key in INSTALL_MULTI_FORBIDDEN:
        _nonempty_str(install[str_key], f"install.{str_key}", path)
    if "{version_number}" not in install["package_name_template"]:
        raise ReleaseConfigError(f"{path} 的 install.package_name_template 必须含 {{version_number}}")
    solo_forbidden = sorted(set(SOLO_FORBIDDEN_KEYS) & set(install))
    if solo_forbidden:
        raise ReleaseConfigError(
            f"{path} 的 install 为单包模式，多包专属键不得出现：{'、'.join(solo_forbidden)}")
    _require_lead_body(install, path)
