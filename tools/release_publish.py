"""发版后自动同步飞书的发布脚本（独立入口，发版工具在标签一致后调用）。

用途：在一次发版的标签已推齐全部远程之后，把本次发版同步到飞书——读标签里的
CHANGELOG 版本节、导出标签快照、按配置产出工件（源码快照 / 打包命令 / diffstat）、
定位安装包文件，再调用 release_publish_docs 把新条目、附件、总览表、主文档清单
与更新说明写入两篇飞书文档，最后按配置发送通知。--dry-run 全程只读（仅读取
飞书文档做幂等判断），不产生任何写入。任何一步失败即整体失败并指明步骤与原因。
安装包分两种模式（install.packages 有无）：单包模式要求包清单版本 == 标签版本；
多包模式按 packages 逐包读清单版本（独立于仓标签），组合成组合版本文本
（composite_version）供总览表与清单表同步用。
准备段（版本节读取 / 快照导出 / 工件产出 / 组合版本与包清单读取）在
release_publish_sources.py，本文件保留主流程编排与命令行入口。

主要 Input：--repo 目标仓库路径（必填）、--version 发版标签 vX.Y.Z（必填）、
--config 配置文件路径（可选，默认仓库根 release-publish.json）、--dry-run 只预览。
主要 Output：两篇飞书文档的同步写入与一条通知（正式模式）；控制台中文执行日志；
进程退出码 0 成功 / 1 失败。
"""

import argparse
import hashlib
import sys
import tempfile
from pathlib import Path

from release_config import load_release_config
from release_publish_docs import ReleasePublishError, sync_all
import release_publish_feishu as feishu
from release_publish_sources import (
    _fail,
    build_artifacts,
    composite_version,
    export_snapshot,
    plain_notes,
    previous_release_tag,
    read_manifest_versions_from_snapshot,
    read_manifest_versions_from_tag,
    read_version_section,
    resolve_package_name,
    resolve_package_names,
    verify_publish_ready,
)


# ===========一、主流程编排辅助===========
def _build_ctx(config: dict, version: str, prev_tag: str, date: str, notes_md: str,
               notes_plain: str, artifacts: list, package_file: Path, workdir: Path,
               dry_run: bool, packages: list | None = None,
               package_files: dict | None = None, composite: str | None = None,
               old_composite: str | None = None) -> dict:
    """组装 release_publish_docs 的同步上下文（含两篇文档当前快照）。

    Args:
        config: 完整发布配置。
        version: 本次发版标签。
        prev_tag: 上一发版标签。
        date: 发版日期（YYYY-MM-DD）。
        notes_md: 版本节正文。
        notes_plain: 纯文本摘要。
        artifacts: 工件路径列表。
        package_file: 安装包文件路径（多包模式传 None）。
        workdir: 内容文件工作目录。
        dry_run: 是否只读预览。
        packages: 多包上下文列表（每项 name/version/old_version/new_zip/old_zip；
            None = 单包模式）。
        package_files: {包名: 安装包路径}（多包模式；None = 单包模式）。
        composite: 本次组合版本（多包模式；None = 单包模式）。
        old_composite: 上一发版组合版本（多包模式；None = 单包模式）。
    Returns:
        同步上下文字典。
    """
    ctx = {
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
        "old_package": resolve_package_name(config, prev_tag) if packages is None else None,
        "new_package": package_file.name if packages is None else None,
    }
    if packages is not None:  # 多包模式附加字段（单包步骤不读这些键）
        ctx.update({"packages": packages, "package_files": package_files,
                    "composite_version": composite, "old_composite_version": old_composite})
    return ctx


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


# ===========二、发布主流程===========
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
    packages_cfg = config["install"].get("packages")  # 多包配置（None = 单包模式）
    with tempfile.TemporaryDirectory(prefix="release-publish-") as tmp:
        workdir = Path(tmp)  # 本次发布临时工作目录（结束自动清理）
        snapshot_dir = export_snapshot(repo, workdir, version)
        artifacts_dir = workdir / "artifacts"  # 工件输出目录
        artifacts_dir.mkdir()
        artifacts = build_artifacts(repo, snapshot_dir, artifacts_dir, config, version, prev_tag)
        package_files = None  # {包名: 安装包路径}（多包模式）
        packages_ctx = None  # 多包上下文列表（多包模式）
        composite = None  # 本次组合版本（多包模式）
        old_composite = None  # 上一发版组合版本（多包模式）
        package_file = None  # 单包安装包路径（单包模式）
        if packages_cfg:
            #   多包模式：读本次标签快照与上一发版标签的包清单 → 组合版本 → 逐包定位 zip
            manifest_versions = read_manifest_versions_from_snapshot(snapshot_dir, packages_cfg)
            package_order = list(manifest_versions)  # 包名顺序 = packages 配置顺序
            composite = composite_version(manifest_versions, package_order)
            prev_versions = read_manifest_versions_from_tag(repo, prev_tag, packages_cfg)
            old_composite = composite_version(prev_versions, package_order)
            zip_names = resolve_package_names(packages_cfg, manifest_versions, package_order)  # 新 zip 名
            old_zip_names = resolve_package_names(packages_cfg, prev_versions, package_order)  # 旧 zip 名
            package_files = {name: artifacts_dir / zip_names[name] for name in package_order}
            missing = [path.name for path in package_files.values() if not path.is_file()]
            if missing:
                raise _fail("定位安装包",
                            f"配置的工件没有产出预期的安装包：{'、'.join(missing)}（工件目录: "
                            f"{', '.join(a.name for a in artifacts) or '（空）'}）")
            packages_ctx = [{"name": name, "version": manifest_versions[name],
                             "old_version": prev_versions[name],
                             "new_zip": zip_names[name], "old_zip": old_zip_names[name]}
                            for name in package_order]
            print(f"====定位安装包====: {'、'.join(path.name for path in package_files.values())}"
                  f"（组合版本 {composite}；上一发版组合 {old_composite}）")
        else:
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
                         artifacts, package_file, workdir, dry_run,
                         packages=packages_ctx, package_files=package_files,
                         composite=composite, old_composite=old_composite)
        sync_all(ctx)
    if not dry_run:
        print(f"====飞书发布完成====: {config['label']} {version}")


# ===========三、命令行入口===========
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
