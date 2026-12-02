"""WorkBuddy 上传包构建：从插件目录打 aquilair-skill-forge-<version>.zip。

用途：发版同步飞书的 command 工件调用本脚本，在标签快照内直接构建
WorkBuddy 安装包 zip——zip 根目录为 aquilair-skill-forge/，内容为
plugins/aquilair-skill-forge/ 整目录（.codebuddy-plugin 清单 / agents 人设 /
avatars 头像 / skills 技能 / tools 工具链 / evals 评估协议，两宿主清单
随包），与 my-experts 市场装配形态一致。
主要 Input：--out 输出目录（必填；zip 写入其中，文件名取清单版本）。
主要 Output：<out>/aquilair-skill-forge-<version>.zip（deflate、正斜杠路径、
无目录条目）；版本读 plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json。
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path

# PLUGIN_ROOT：插件根目录（本脚本位于仓库 tools/release/，插件在其上两级的 plugins/aquilair-skill-forge）
PLUGIN_ROOT = Path(__file__).resolve().parents[2] / "plugins" / "aquilair-skill-forge"
# MANIFEST：WorkBuddy 清单路径（版本号来源）
MANIFEST = PLUGIN_ROOT / ".codebuddy-plugin" / "plugin.json"
# PACKAGE_NAME：zip 内根目录名（WorkBuddy Expert 规范：插件名即目录名）
PACKAGE_NAME = "aquilair-skill-forge"
# SKIP_DIRS / SKIP_SUFFIXES：不入包的运行残留与编译产物
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".meta-cache"}
SKIP_SUFFIXES = (".pyc", ".zip")


# ===========一、版本与清单读取==========
def read_version() -> str:
    """读 WorkBuddy 清单的版本号。

    Args:
        无。
    Returns:
        形如 "0.3.3" 的语义化版本字符串。
    Raises:
        SystemExit: 清单缺失或无 version 字段时终止（中文报错）。
    """
    if not MANIFEST.is_file():
        raise SystemExit(f"[错误] 找不到清单: {MANIFEST}")
    version = json.loads(MANIFEST.read_text(encoding="utf-8")).get("version")
    if not version:
        raise SystemExit(f"[错误] 清单缺 version 字段: {MANIFEST}")
    return version


# ===========二、打包执行==========
def pack(out_dir: Path) -> Path:
    """收集插件目录全部文件并写入 zip。

    Args:
        out_dir: zip 输出目录（不存在则创建）。
    Returns:
        生成的 zip 文件路径。
    """
    version = read_version()
    files = []  # 待入包文件列表（按路径排序，保证 zip 内容可复现）
    for path in sorted(PLUGIN_ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(PLUGIN_ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name.endswith(SKIP_SUFFIXES):
            continue
        files.append(path)
    if not files:
        raise SystemExit(f"[错误] 插件目录无文件可打包: {PLUGIN_ROOT}")
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{PACKAGE_NAME}-{version}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            # entry：zip 内条目名，正斜杠分隔、无目录条目
            entry = f"{PACKAGE_NAME}/{path.relative_to(PLUGIN_ROOT).as_posix()}"
            archive.write(path, arcname=entry)
    return zip_path


# ===========三、模块入口==========
def main() -> int:
    """命令行入口：构建并报告结果。

    Returns:
        进程退出码：0=成功，1=失败，2=参数错误。
    """
    parser = argparse.ArgumentParser(description="构建 WorkBuddy 上传 zip（aquilair-skill-forge-<版本>.zip）")
    parser.add_argument("--out", required=True, type=Path, help="zip 输出目录")
    args = parser.parse_args()
    zip_path = pack(args.out)
    size_kb = zip_path.stat().st_size // 1024
    print(f"====打包完成====: {zip_path}（{size_kb}KB，版本 {read_version()}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
