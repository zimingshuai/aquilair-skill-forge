r"""同事插件市场 zip 解析：识别 zip 内插件目录并提取插件内容与清单版本。

主要 Input：同事回传的普通 zip——同事把他本机 %USERPROFILE%\.workbuddy\plugins\
marketplaces\my-experts\plugins\ 下的插件目录直接压缩所得，支持两种压缩习惯：
插件目录平铺在 zip 根、或整体包一层目录。主要 Output：MarketplaceZip 解析结果——
{zip 插件目录名: {插件内相对路径: 内容}}、各插件清单 name/version（同事所装版本，
仅供参考）、被忽略的顶层非插件内容清单（散文件与无清单目录，报告注明）。
"""

import json
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

# PLUGIN_MANIFEST：判定「顶层目录=插件」的清单标志（同事市场插件必备文件，zip 内正斜杠路径）
PLUGIN_MANIFEST = ".codebuddy-plugin/plugin.json"
# EXCLUDED_DIR_NAMES：比对域排除的运行时目录（包缓存 / 测试缓存 / git 元数据）
EXCLUDED_DIR_NAMES = {"__pycache__", ".meta-cache", ".pytest_cache", ".git"}
# EXCLUDED_FILE_NAMES：排除的市场运行时标记文件（插件被占用 / 孤儿登记）
EXCLUDED_FILE_NAMES = {".in_use", ".orphaned_at"}
# EXCLUDED_SUFFIXES：排除的痕迹后缀（字节码、嵌套压缩包）
EXCLUDED_SUFFIXES = (".pyc", ".zip")


class MarketplaceZipError(Exception):
    """市场 zip 解析失败（zip 损坏 / 无插件目录 / 插件清单异常）——消息为中文。"""


def is_excluded(rel_parts: Tuple[str, ...]) -> bool:
    """判断插件内相对路径是否属于运行时痕迹排除项。

    Args:
        rel_parts: 相对路径各段元组（末段为文件名）。
    Returns:
        True 表示应排除（缓存目录 / 运行时标记 / 字节码与嵌套 zip）。
    """
    #   目录段（非末段）命中缓存目录即排除；末段比对运行时标记文件名与痕迹后缀
    if any(part in EXCLUDED_DIR_NAMES for part in rel_parts[:-1]):
        return True
    last = rel_parts[-1]
    return last in EXCLUDED_FILE_NAMES or last.endswith(EXCLUDED_SUFFIXES)


@dataclass
class MarketplaceZip:
    """同事市场 zip 的解析结果（比对与采纳的数据源）。

    Input：load_marketplace_zip 解包产出。对外能力：列插件名、按插件名取文件内容。
    属性说明：
        zip_path: zip 文件路径。
        plugins: {zip 插件目录名: {插件内相对路径: 文件内容字节串}}（已排除运行时痕迹）。
        manifest_names: {zip 插件目录名: 清单 name 字段}（与目录名可能不同，报告注明）。
        versions: {zip 插件目录名: 清单 version}（同事所装版本，仅供参考）。
        ignored: 被忽略的顶层非插件内容描述列表（相对扫描层的路径）。
        wrapped_dir: 剥掉的外层目录名（插件平铺在 zip 根时为空串）。
    """
    zip_path: Path
    plugins: Dict[str, Dict[str, bytes]]
    manifest_names: Dict[str, str]
    versions: Dict[str, str]
    ignored: List[str]
    wrapped_dir: str

    def plugin_names(self) -> List[str]:
        """返回全部 zip 插件目录名（排序后）。

        Returns:
            插件目录名列表。
        """
        return sorted(self.plugins)

    def file_bytes(self, plugin: str, rel: str) -> bytes:
        """取某插件内某文件的同事内容。

        Args:
            plugin: zip 插件目录名。
            rel: 插件内相对路径。
        Returns:
            文件内容字节串。
        """
        return self.plugins[plugin][rel]


def _scan_level(entries: Dict[str, bytes], prefix: str) -> Tuple[List[str], List[str]]:
    """在给定前缀层级下扫描，识别插件目录并登记被忽略的顶层内容。

    Args:
        entries: {zip 条目全路径: 内容}（已滤目录条目与重复条目）。
        prefix: 当前扫描前缀（"" 表示 zip 根，剥层后形如 "外层目录/"）。
    Returns:
        (含插件清单的顶层目录名列表, 被忽略的顶层内容描述列表——顶层散文件与无清单目录)。
    """
    is_plugin: Dict[str, bool] = {}  # 顶层名 -> 其下是否存在插件清单
    loose: List[str] = []            # 顶层散文件（相对当前扫描层）
    for path in entries:
        rest = path[len(prefix):]
        head, sep, tail = rest.partition("/")
        if not sep:  # 当前层散文件：不入比对域，登记忽略
            loose.append(rest)
            continue
        if not is_plugin.get(head) and tail == PLUGIN_MANIFEST:
            is_plugin[head] = True
        is_plugin.setdefault(head, False)
    plugins = sorted(name for name, ok in is_plugin.items() if ok)
    ignored = sorted(loose + ["%s/" % name for name, ok in is_plugin.items() if not ok])
    return plugins, ignored


def load_marketplace_zip(zip_path: Path) -> MarketplaceZip:
    """解包同事市场 zip：扫描插件目录、提取内容与清单版本、登记忽略项。

    支持两种压缩习惯：插件目录平铺在 zip 根；或整体包一层目录（zip 根无插件且
    唯一顶层目录之下存在插件目录时，剥掉该层重新扫描）。

    Args:
        zip_path: zip 文件路径。
    Returns:
        MarketplaceZip 解析结果。
    Raises:
        MarketplaceZipError: zip 损坏、zip 内重复条目、无任何插件目录（报错指名，
            提示应压缩 my-experts\\plugins\\ 下的插件目录）或插件清单不是合法 JSON。
    """
    #   1. 读取全部文件条目（目录条目丢弃，重复条目报错不静默吞）
    try:
        with zipfile.ZipFile(zip_path) as zf:
            entries: Dict[str, bytes] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.filename in entries:
                    raise MarketplaceZipError("zip 内重复条目：%s" % info.filename)
                entries[info.filename] = zf.read(info.filename)
    except zipfile.BadZipFile as exc:
        raise MarketplaceZipError("不是合法 zip 文件（%s）：%s" % (zip_path, exc))
    #   2. 先按 zip 根扫描；无插件且唯一顶层目录之下有插件 → 判定为整体包一层，剥层重扫
    plugin_names, ignored = _scan_level(entries, "")
    wrapped_dir = ""
    if not plugin_names:
        first_segments = {path.split("/", 1)[0] for path in entries if "/" in path}
        if len(first_segments) == 1:
            candidate = next(iter(first_segments)) + "/"
            nested_names, nested_ignored = _scan_level(entries, candidate)
            if nested_names:
                plugin_names, ignored, wrapped_dir = nested_names, nested_ignored, candidate[:-1]
    #   3. 一个插件目录都没有：中文报错指名（提示正确压缩方式）
    if not plugin_names:
        raise MarketplaceZipError(
            "zip 内没有任何插件目录（应压缩同事本机 my-experts\\plugins\\ 下含 %s 的插件目录）：%s"
            % (PLUGIN_MANIFEST, zip_path))
    #   4. 逐插件提取内容（排除运行时痕迹）并解析清单 name/version
    plugins: Dict[str, Dict[str, bytes]] = {}
    manifest_names: Dict[str, str] = {}
    versions: Dict[str, str] = {}
    prefix = (wrapped_dir + "/") if wrapped_dir else ""
    for name in plugin_names:
        base = prefix + name + "/"
        files: Dict[str, bytes] = {}
        for path, data in entries.items():
            if not path.startswith(base):
                continue
            rel = path[len(base):]
            if is_excluded(tuple(rel.split("/"))):
                continue
            files[rel] = data
        try:
            manifest = json.loads(files[PLUGIN_MANIFEST].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketplaceZipError("插件清单不是合法 JSON（%s / %s）：%s" % (name, PLUGIN_MANIFEST, exc))
        plugins[name] = files
        manifest_names[name] = str(manifest.get("name") or name)
        versions[name] = str(manifest.get("version") or "?")
    return MarketplaceZip(zip_path=zip_path, plugins=plugins, manifest_names=manifest_names,
                          versions=versions, ignored=ignored, wrapped_dir=wrapped_dir)


# ===========模块调试入口==========
if __name__ == "__main__":
    # 临时构造一个「整体包一层目录」的最小市场 zip，验证识别、剥层与忽略登记
    with tempfile.TemporaryDirectory(prefix="marketplace-zip-demo-") as demo:
        demo_zip = Path(demo) / "demo.zip"
        with zipfile.ZipFile(demo_zip, "w", zipfile.ZIP_DEFLATED) as zout:
            # bundle/ 为整体包裹的外层目录；stray-dir/ 为无清单目录（应被登记忽略）
            zout.writestr("bundle/demo-pack/.codebuddy-plugin/plugin.json",
                          json.dumps({"name": "demo-pack", "version": "1.0.0"}))
            zout.writestr("bundle/demo-pack/skills/demo/SKILL.md", "# demo\n")
            zout.writestr("bundle/demo-pack/__pycache__/x.pyc", b"")
            zout.writestr("bundle/stray-dir/notes.txt", "无清单目录")
        result = load_marketplace_zip(demo_zip)
        print("插件:", result.plugin_names(), "剥层:", result.wrapped_dir, "忽略:", result.ignored)
