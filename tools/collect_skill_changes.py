r"""同事端技能改动收集：一键把本机 Aquilair 专家的技能改动打包成回流 zip。

背景：同事（无 GitLab 账号、宿主 WorkBuddy）通过一键安装链接安装 Aquilair 专家后，
会直接修改本机技能副本（SKILL.md / references / scripts）。升级专家会覆盖本地改动，
因此收集必须发生在升级前——本脚本即「升级前最后一道动作」。

主要 Input：无参数（收集 AQUILAIR_EXPERTS 清单内已安装专家）；--all（收集全部已
安装插件）。安装登记事实源（只读）：%USERPROFILE%\.workbuddy\plugins\
installed_plugins.json，条目键 <插件名>@<市场名>，installPath 指向技能运行时目录。
主要 Output：当前工作目录 skill-changes-YYYYMMDD-HHMMSS.zip（manifest.json 指纹
清单 + payload/<专家名>/skills/<技能名>/ 全量文件），控制台中文逐步输出。

运行方式（同事机通常没有装 Python）：用 WorkBuddy 自带解释器——
  "<WorkBuddy 安装目录>\binaries\python\versions\<版本>\python.exe" collect_skill_changes.py
"""

import argparse
import hashlib
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

# AQUILAIR_EXPERTS：Aquilair 分发对象清单（默认收集范围）——同事只装了清单内的专家，
# 按需增删专家名即可扩展收集范围；登记里没有的名字自动忽略
AQUILAIR_EXPERTS = [
    "aquilair-fde",
    "fnb-inventory-analyst",
    "mfg-transfer-planner",
    "launch-poc-advisor",
    "xgimi-supply-demand-balancer",
    "aquilair-skill-forge",
]

# REGISTRY_PATH：WorkBuddy 安装登记（唯一事实源，只读不写）
REGISTRY_PATH = Path.home() / ".workbuddy" / "plugins" / "installed_plugins.json"

# EXCLUDED_DIRS / EXCLUDED_SUFFIX：收集排除项——构建缓存与字节码不参与回流
EXCLUDED_DIRS = {"__pycache__", ".meta-cache"}
EXCLUDED_SUFFIX = ".pyc"


class CollectError(Exception):
    """收集失败（登记缺失 / 清单内专家未安装 / 无可收集内容）——消息为中文。"""


def is_excluded(path: Path) -> bool:
    """判断路径是否属于收集排除项。

    Args:
        path: 待判断的文件或目录路径。
    Returns:
        True 表示应排除（构建缓存 / 字节码 / 元缓存）。
    """
    return any(part in EXCLUDED_DIRS for part in path.parts) or path.suffix == EXCLUDED_SUFFIX


def sha256_of(path: Path) -> str:
    """计算文件 sha256 指纹（分块读取，兼容大文件）。

    Args:
        path: 文件路径。
    Returns:
        十六进制 sha256 字符串。
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_registry() -> Dict[str, List[dict]]:
    """读取 WorkBuddy 安装登记并返回插件条目映射。

    Returns:
        installed_plugins.json 的 plugins 字段（键 <插件名>@<市场名>，值条目列表）。
    Raises:
        CollectError: 登记文件不存在或不是合法 JSON（登记被损坏，无法定位技能）。
    """
    if not REGISTRY_PATH.is_file():
        raise CollectError("安装登记不存在：%s（本机可能从未安装过任何插件）" % REGISTRY_PATH)
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        return data["plugins"]
    except (ValueError, KeyError) as exc:
        raise CollectError("安装登记不是预期 JSON 结构（%s）：%s" % (REGISTRY_PATH, exc))


def resolve_experts(registry: Dict[str, List[dict]], collect_all: bool) -> List[Tuple[str, str, dict]]:
    """从登记解析待收集专家：默认清单内专家，--all 为全部已安装插件。

    Args:
        registry: read_registry 返回的插件条目映射。
        collect_all: True 表示 --all（收集全部），False 只收集 AQUILAIR_EXPERTS 清单内专家。
    Returns:
        命中的 (插件名, 市场名, 登记条目) 列表（保持登记键顺序）。
    Raises:
        CollectError: 默认模式下清单内专家一个都不在登记里（可能尚未安装）。
    """
    hits: List[Tuple[str, str, dict]] = []  # 命中的 (插件名, 市场名, 条目) 三元组
    for key, entries in registry.items():
        plugin_name, _, market = key.rpartition("@")
        if not collect_all and plugin_name not in AQUILAIR_EXPERTS:
            continue
        hits.append((plugin_name, market, entries[0]))
    if not hits and not collect_all:
        raise CollectError("登记里找不到任何清单内专家（%s），可能尚未安装——"
                           "请先用一键安装链接安装后再收集" % "、".join(AQUILAIR_EXPERTS))
    return hits


def collect_files(install_path: Path) -> List[Path]:
    """收集 installPath/skills/ 下全部待打包文件（排除构建缓存类）。

    Args:
        install_path: 专家运行时目录（登记 installPath）。
    Returns:
        文件路径列表（按路径排序，保证 manifest 与 zip 内容稳定）。
    Raises:
        CollectError: installPath 不存在（登记与磁盘不一致，目录可能已被清理）。
    """
    if not install_path.is_dir():
        raise CollectError("installPath 不存在（登记与磁盘不一致）：%s" % install_path)
    skills_dir = install_path / "skills"
    if not skills_dir.is_dir():
        return []  # 无 skills/ 目录的插件不属于技能分发对象，跳过
    return sorted(p for p in skills_dir.rglob("*") if p.is_file() and not is_excluded(p))


def build_zip(experts: Dict[str, dict]) -> Path:
    """把收集结果写成回流 zip（manifest 指纹清单 + payload 全量文件）。

    Args:
        experts: 专家名 -> {"market","version","install_path","files"} 预收集结果
            （files 在本函数内逐文件补齐 sha256 指纹）。
    Returns:
        写好的 zip 文件路径（位于当前工作目录）。
    """
    zip_path = Path.cwd() / ("skill-changes-%s.zip" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    manifest = {"collected_at": datetime.now().isoformat(), "experts": experts}
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, entry in experts.items():
            install_path = Path(entry["install_path"])
            for file_path in collect_files(install_path):
                rel = file_path.relative_to(install_path / "skills")
                rel_posix = rel.as_posix()  # 技能内相对路径（正斜杠，跨平台一致）
                experts[name]["files"][rel_posix] = sha256_of(file_path)
                # payload 内路径与 manifest 键对齐：payload/<专家>/skills/<技能内相对路径>
                zf.write(file_path, "payload/%s/skills/%s" % (name, rel_posix))
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return zip_path


def main() -> int:
    """收集入口：读登记 -> 解析专家 -> 逐专家收集 -> 打包 zip -> 打印提示。

    Returns:
        进程退出码：成功 0，收集失败 1。
    """
    parser = argparse.ArgumentParser(description="收集本机 Aquilair 专家技能改动为回流 zip（升级专家前运行）")
    parser.add_argument("--all", action="store_true", help="收集全部已安装插件（默认只收集 Aquilair 专家清单）")
    args = parser.parse_args()
    print("====读取安装登记====: %s" % REGISTRY_PATH)
    try:
        registry = read_registry()
        entries = resolve_experts(registry, args.all)
        experts: Dict[str, dict] = {}  # 专家名 -> manifest 条目（market/version/install_path/files）
        for plugin_name, market, entry in entries:
            files = collect_files(Path(entry["installPath"]))
            if not files:
                print("====跳过无技能目录====: %s@%s（installPath 下无 skills/，非技能分发对象）"
                      % (plugin_name, market))
                continue
            experts[plugin_name] = {"market": market, "version": entry.get("version", ""),
                                    "install_path": entry["installPath"], "files": {}}
            print("====收集专家====: %s@%s v%s（%d 个文件）"
                  % (plugin_name, market, entry.get("version", ""), len(files)))
        if not experts:
            raise CollectError("清单内专家均无 skills/ 目录，无可收集内容——请确认安装的是 Aquilair 专家包")
        zip_path = build_zip(experts)
        total = sum(len(e["files"]) for e in experts.values())
        print("====打包完成====: %s（专家 %d 个，文件 %d 个，%.1f KB）"
              % (zip_path.name, len(experts), total, zip_path.stat().st_size / 1024))
        print("把此文件通过飞书发给 字帅；注意：收集之后、对方合入之前，不要升级专家（升级会覆盖本地改动）。")
        return 0
    except CollectError as exc:
        print("====收集失败====: %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
