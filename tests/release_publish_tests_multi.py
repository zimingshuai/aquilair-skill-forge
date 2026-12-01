"""发版同步飞书多包显式清单用例（T8 组合版本解析 / T9 多包配置校验）与共用夹具。

主要 Input：tools/release/release_publish*.py；T9 在临时三仓环境变异配置逐例校验；
本文件另承载多包步骤用例（tests_multi_steps）共用的夹具——PACKAGES_CTX 上下文、
_install_doc 主文档快照构造、_multi_ctx 同步上下文与 _setup_multi_tags 夹具仓。
主要 Output：经 check 回调逐断言上报；全程只在系统临时目录建仓写文件，不碰飞书。
"""

import json
import sys
from pathlib import Path

from release_publish_testkit import (PACK_SCRIPT_MULTI, _commit_file, _expect_error,
                                     _git, _write_full_config, temp_env)
from release_publish import composite_version
from release_publish_docs import step_b4, step_b5, step_b6
from release_publish_docs_multi import _b1_package_cell_multi, _b1_version_cell_multi
from release_config import load_release_config, ReleaseConfigError
import release_publish_feishu as feishu
import xml.etree.ElementTree as ET
import tempfile


# ===========一、多包夹具===========
# PACKAGES_CTX：多包上下文（fnb 与 xgimi 升版、mfg/launch 未升——覆盖新旧名相同分支）
PACKAGES_CTX = [
    {"name": "fnb-inventory-analyst", "version": "1.3.1", "old_version": "1.3.0",
     "new_zip": "fnb-inventory-analyst-1.3.1.zip", "old_zip": "fnb-inventory-analyst-1.3.0.zip"},
    {"name": "mfg-transfer-planner", "version": "1.3.0", "old_version": "1.3.0",
     "new_zip": "mfg-transfer-planner-1.3.0.zip", "old_zip": "mfg-transfer-planner-1.3.0.zip"},
    {"name": "launch-poc-advisor", "version": "1.3.0", "old_version": "1.3.0",
     "new_zip": "launch-poc-advisor-1.3.0.zip", "old_zip": "launch-poc-advisor-1.3.0.zip"},
    {"name": "xgimi-supply-demand-balancer", "version": "1.1.1", "old_version": "1.1.0",
     "new_zip": "xgimi-supply-demand-balancer-1.1.1.zip", "old_zip": "xgimi-supply-demand-balancer-1.1.0.zip"},
]
# COMPOSITE_NEW / COMPOSITE_OLD：与 PACKAGES_CTX 对应的新旧组合版本文本
COMPOSITE_NEW = "v1.3.1（fnb）＋ v1.3.0（mfg / launch）＋ v1.1.1（xgimi）"
COMPOSITE_OLD = "v1.3.0（fnb / mfg / launch）＋ v1.1.0（xgimi）"


def _multi_config() -> dict:
    """构造多包（hub 形态）合法发布配置：install 无单包专属键、packages 四包。"""
    return {
        "remotes": ["up", "mirror"], "label": "aquilair-business-hub",
        "changelog_doc_url": "https://fake.example/docx/ChangelogFake",
        "install_doc_url": "https://fake.example/docx/InstallFake",
        "record": {"group_heading": "业务应用包记录：", "title_prefix": "业务应用包"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（",
                     "row_label": "业务应用 · 四独立专家包",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "fnb-inventory-analyst",
                    "columns": {"package": 0, "version": 1, "content": 2},
                    "profile_lead": "业务应用",
                    "profile_body": "（四独立专家包）：一域一独立专家",
                    "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
                    "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
                    "current_state_prefix": "现行形态（",
                    "packages": [
                        {"manifest": "fnb-inventory-analyst/.codebuddy-plugin/plugin.json",
                         "package_name_template": "fnb-inventory-analyst-{version_number}.zip"},
                        {"manifest": "mfg-transfer-planner/.codebuddy-plugin/plugin.json",
                         "package_name_template": "mfg-transfer-planner-{version_number}.zip"},
                        {"manifest": "launch-poc-advisor/.codebuddy-plugin/plugin.json",
                         "package_name_template": "launch-poc-advisor-{version_number}.zip"},
                        {"manifest": "xgimi-supply-demand-balancer/.codebuddy-plugin/plugin.json",
                         "package_name_template": "xgimi-supply-demand-balancer-{version_number}.zip"},
                    ]},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", PACK_SCRIPT_MULTI, "--out", "{out_dir}"],
                       "manifest": "fnb-inventory-analyst/.codebuddy-plugin/plugin.json"},
                      {"type": "diffstat"}],
        "notify": {"target_type": "user", "target_id": "ou_test_placeholder", "identity": "user",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"},
    }


def _pack_script_multi(omit: str = "") -> str:
    """生成多包假打包脚本源码（新布局：遍历仓库根子目录按 .codebuddy-plugin 清单产 zip）。

    Args:
        omit: 不产出该包名（造「缺一」场景）；空串产全部四包。
    Returns:
        脚本源码文本。
    """
    return ('"""测试用假多包打包脚本：按各包 .codebuddy-plugin 清单 version 产出安装包 zip。"""\n'
            'import argparse, json, sys\nfrom pathlib import Path\n\n\n'
            'def main() -> int:\n'
            '    parser = argparse.ArgumentParser(); parser.add_argument("--out", required=True)\n'
            '    args = parser.parse_args()\n'
            '    src = Path(__file__).resolve().parents[1]\n'
            '    for pkg_dir in sorted(src.iterdir()):\n'
            '        manifest_path = pkg_dir / ".codebuddy-plugin" / "plugin.json"\n'
            '        if not pkg_dir.is_dir() or not manifest_path.is_file():\n'
            '            continue\n'
            '        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))\n'
            f'        if manifest["name"] == {omit!r}:\n'
            '            continue\n'
            '        (Path(args.out) / (manifest["name"] + "-" + manifest["version"] + ".zip"))'
            '.write_bytes(b"fake multi package")\n'
            '    return 0\n\n\n'
            'if __name__ == "__main__":\n    sys.exit(main())\n')


def _install_doc(package_cell: str, version_cell: str, li_text: str,
                 state_text: str, figure_names: list) -> tuple:
    """构造多包步骤用例的主文档快照（raw_xml, tree），形态对齐实测正式文档。

    Args:
        package_cell: 清单表包名格文本（不含加粗行，模板自带）。
        version_cell: 清单表版本格文本。
        li_text: 安装步骤列表项文本。
        state_text: 现行形态段正文（日期固定 2026-01-02，与用例 ctx 的 01-03 区分）。
        figure_names: 附件卡片名列表。
    Returns:
        (raw_xml, 解析树)。
    """
    figures = "".join(f'<figure><source name="{name}"/></figure>' for name in figure_names)
    raw = ('<p id="i0">Aquilair 插件安装包</p>'
           '<table><thead><tr><th><p id="th1">安装包</p></th><th><p id="th2">版本</p></th>'
           '<th><p id="th3">内容</p></th></tr></thead><tbody><tr>'
           f'<td><p id="tp1"><b>业务应用·四独立专家包</b><br/>{package_cell}</p></td>'
           f'<td><p id="tv1">{version_cell}</p></td>'
           f'<td><p id="tc1">一域一独立专家</p></td>'
           '</tr></tbody></table>'
           f'<ol><li id="tl1">{li_text}</li></ol>'
           f'<p id="ts1"><b>现行形态（2026-01-02）</b>：{state_text}</p>'
           f'{figures}')
    return raw, ET.fromstring("<root>" + raw + "</root>")


def _multi_ctx(dry_run: bool, install_snap: tuple, packages: list | None = PACKAGES_CTX) -> dict:
    """构造多包步骤用例的同步上下文（dry_run 只做本地判断，不调飞书）。

    Args:
        dry_run: 是否只读预览。
        install_snap: 主文档快照三元组 (revision, raw_xml, tree)。
        packages: 多包上下文列表；None 模拟单包（本文件多包用例不用）。
    Returns:
        同步上下文字典。
    """
    return {
        "dry_run": dry_run, "workdir": Path(tempfile.gettempdir()), "config": _multi_config(),
        "changelog_url": "https://fake.example/docx/ChangelogFake",
        "install_url": "https://fake.example/docx/InstallFake",
        "changelog": (1, "<p id=\"x0\">占位</p>", ET.fromstring("<root><p id=\"x0\">占位</p></root>")),
        "install": install_snap,
        "label": "aquilair-business-hub", "version": "v0.6.1", "version_number": "0.6.1",
        "prev_tag": "v0.6.0", "date": "2026-01-03",
        "notes_md": "- 多包发版要点", "notes_plain": "多包发版要点",
        "artifacts": [], "package_file": None, "old_package": None, "new_package": None,
        "packages": packages,
        "package_files": {p["name"]: Path(tempfile.gettempdir()) / p["new_zip"] for p in (packages or [])},
        "composite_version": COMPOSITE_NEW, "old_composite_version": COMPOSITE_OLD,
    }


def _b1_cells(tree, install_cfg: dict) -> list:
    """按 install 配置取清单表本体行的格列表（多包用例公共定位）。"""
    return feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])


def _setup_multi_tags(env, omit: str = "") -> None:
    """搭多包夹具仓：配置 + 假多包打包脚本 + 四包清单 + 双版本节，全部推两远程。

    Args:
        env: 三仓环境。omit: 传给假打包脚本的不产出包名（缺一场景）。
    """
    _write_full_config(env, _multi_config())
    _commit_file(env.repo, PACK_SCRIPT_MULTI, _pack_script_multi(omit), "chore: 多包打包脚本")
    for pkg, ver in (("fnb-inventory-analyst", "1.3.1"), ("mfg-transfer-planner", "1.3.0"),
                     ("launch-poc-advisor", "1.3.0"), ("xgimi-supply-demand-balancer", "1.1.1")):
        _commit_file(env.repo, f"{pkg}/.codebuddy-plugin/plugin.json",
                     json.dumps({"name": pkg, "version": ver}, ensure_ascii=False), "chore: 包清单")
    changelog = "## v0.6.0（2026-01-01）｜发版 tag `v0.6.0`\n- 基线版本\n"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.0")
    _git(env.repo, "tag", "v0.6.0")
    changelog = f"## v0.6.1（2026-01-02）｜发版 tag `v0.6.1`\n- 多包发版\n\n{changelog}"
    _commit_file(env.repo, "CHANGELOG.md", changelog, "chore(release): v0.6.1")
    _git(env.repo, "tag", "v0.6.1")
    _git(env.repo, "push", "up", "master", "v0.6.0", "v0.6.1")
    _git(env.repo, "push", "mirror", "master", "v0.6.0", "v0.6.1")


# ===========二、T8 / T9 用例===========
def case_t8(check) -> None:
    """T8 组合版本解析：分组、顺序（首次出现序）、全角＋、短名与版本形态断言。"""
    versions = {"fnb-inventory-analyst": "1.3.1", "mfg-transfer-planner": "1.3.0",
                "launch-poc-advisor": "1.3.0", "xgimi-supply-demand-balancer": "1.1.1"}
    order = list(versions)  # 包名顺序（fnb / mfg / launch / xgimi）
    actual = composite_version(versions, order)
    check("分组按版本聚合、组内「 / 」、组间全角＋", actual == COMPOSITE_NEW, actual)
    check("短名取包名第一个连字符前的段", "（fnb）" in actual and "（xgimi）" in actual, actual)
    actual2 = composite_version({"pkg-a": "2.0.0", "pkg-b": "1.0.0", "pkg-c": "2.0.0"},
                                ["pkg-a", "pkg-b", "pkg-c"])
    check("组序保持版本首次出现序", actual2 == "v2.0.0（pkg / pkg）＋ v1.0.0（pkg）", actual2)
    _expect_error(check, "版本带 v 前缀非法", "数字.数字.数字",
                  lambda: composite_version({"a": "v1.2.3"}, ["a"]))
    _expect_error(check, "版本为空非法", "数字.数字.数字",
                  lambda: composite_version({"a": ""}, ["a"]))
    _expect_error(check, "order 包缺版本", "数字.数字.数字",
                  lambda: composite_version({"a": "1.0.0"}, ["a", "b"]))


def case_t9(check) -> None:
    """T9 多包配置校验：合法多包通过；互斥 / 缺 manifest / 模板缺占位符 / 空数组报错。"""
    with temp_env("pub-t9-") as env:
        base = _multi_config()  # 多包合法配置（逐例深拷贝后变异）
        config_path = env.base / "cfg.json"  # 变异配置的存放路径
        config_path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        loaded = load_release_config(env.repo, config_path=config_path)
        check("多包合法配置通过且返回整字典",
              isinstance(loaded, dict) and loaded["label"] == "aquilair-business-hub",
              str(loaded)[:80] if loaded else "None")
        check("note_template 无 {version} 合法（hub 线更新说明不带版本号）",
              "{version}" not in base["install"]["note_template"] and "{notes}" in base["install"]["note_template"], "")
        import copy  # 深拷贝构造变异用例
        cases = []  # (用例名, 变异后配置, 消息必须含的关键字)
        for extra in ("package_name_template", "install_step_prefix"):
            mutated = copy.deepcopy(base)
            mutated["install"][extra] = "解压 fnb-inventory-analyst-"
            cases.append((f"packages 与 {extra} 互斥", mutated, extra))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"][0]["manifest"]
        cases.append(("packages 项缺 manifest", mutated, "manifest"))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"][1]["package_name_template"]
        cases.append(("packages 项缺模板", mutated, "package_name_template"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"][0]["package_name_template"] = "fnb-inventory-analyst.zip"
        cases.append(("packages 项模板缺占位符", mutated, "{version_number}"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"] = []
        cases.append(("packages 空数组", mutated, "非空对象数组"))
        mutated = copy.deepcopy(base)
        mutated["install"]["packages"].append({"manifest": "x/plugin.json"})
        cases.append(("packages 项未知键外缺模板", mutated, "package_name_template"))
        mutated = copy.deepcopy(base)
        del mutated["install"]["packages"]  # 多包 base 本无单包键：删 packages 后即「单包模式缺两键」
        cases.append(("缺 packages 且缺单包键", mutated, "install_step_prefix"))
        for name, config_dict, keyword in cases:
            config_path.write_text(json.dumps(config_dict, ensure_ascii=False), encoding="utf-8")
            try:
                result = load_release_config(env.repo, config_path=config_path)
                check(f"{name}报错", False, f"未抛异常，返回 {str(result)[:60]}")
            except ReleaseConfigError as exc:
                check(f"{name}报错", keyword in str(exc), str(exc)[:160])


# MULTI_CASES：本文件用例清单（runner 注册执行）
MULTI_CASES = [("T8 组合版本解析", case_t8), ("T9 多包配置校验", case_t9)]
