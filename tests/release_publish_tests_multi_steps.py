"""发版同步飞书多包步骤用例（T10 步骤判断 dry-run 本地 / T11 步骤 7 多包定位子进程）。

主要 Input：tools/release/release_publish*.py 与 release_publish_tests_multi 的夹具
（PACKAGES_CTX / _install_doc / _multi_ctx / _b1_cells / _setup_multi_tags）；
T10 全程本地判断不调飞书；T11 以子进程运行 release_publish（缺一 zip 报错 / 四包齐
定位成功，随后因假文档地址失败属预期）。
主要 Output：经 check 回调逐断言上报；全程只在系统临时目录建仓写文件。
"""

import io
import contextlib
import xml.etree.ElementTree as ET
from pathlib import Path

from release_publish_testkit import PUBLISH, _expect_error, _run_tool, temp_env
from release_publish_docs import step_a3, step_b4, step_b5, step_b6
from release_publish_docs_multi import _b1_package_cell_multi, _b1_version_cell_multi
from release_publish_tests_multi import (COMPOSITE_NEW, COMPOSITE_OLD, PACKAGES_CTX,
                                         _b1_cells, _install_doc, _multi_config, _multi_ctx,
                                         _setup_multi_tags)


# ===========一、T10 多包步骤判断===========
def case_t10(check) -> None:
    """T10 多包步骤判断（dry-run 本地，不调飞书）：B1 包名格/版本格三态、B4、B5、B6、A3。"""
    dirs = " / ".join(p["name"] for p in PACKAGES_CTX)  # 包目录名列表（文档现状形态）
    old_zips = " / ".join(p["old_zip"] for p in PACKAGES_CTX)  # 全部旧 zip 名
    new_zips = " / ".join(p["new_zip"] for p in PACKAGES_CTX)  # 全部新 zip 名
    install_cfg = _multi_config()["install"]  # install 配置（定位参数）
    #   a. B1 包名格三态
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 包名格全静态→跳过", _b1_package_cell_multi(ctx, cells, install_cfg) == "已做过将跳过", "")
    raw, tree = _install_doc(old_zips, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 包名格全旧名→将写入", _b1_package_cell_multi(ctx, cells, install_cfg) == "将写入", "")
    raw, tree = _install_doc(PACKAGES_CTX[0]["old_zip"], COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    _expect_error(check, "B1 包名格部分缺失", "文档与仓库不一致",
                  lambda: _b1_package_cell_multi(ctx, cells, install_cfg))
    #   b. B1 版本格三态
    raw, tree = _install_doc(dirs, COMPOSITE_NEW, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 版本格等于新组合→跳过", _b1_version_cell_multi(ctx, cells, install_cfg) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    check("B1 版本格等于旧组合→将写入", _b1_version_cell_multi(ctx, cells, install_cfg) == "将写入", "")
    raw, tree = _install_doc(dirs, "v9.9.9（wtf）", dirs, "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    cells = _b1_cells(tree, install_cfg)
    _expect_error(check, "B1 版本格其他文本报错", "文档与仓库不一致",
                  lambda: _b1_version_cell_multi(ctx, cells, install_cfg))
    #   c. B4 安装步骤：静态跳过与部分缺失（hub 步骤无版本号，预期静态跳过）
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, f"取独立专家包目录：{dirs}", "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B4 列表项静态→跳过", step_b4(ctx) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, f"解压 {PACKAGES_CTX[0]['old_zip']}", "", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B4 列表项部分缺失", "文档与仓库不一致", lambda: step_b4(ctx))
    #   d. B5 现行形态段：逐包替换、已最新跳过、缺包报错
    old_names = " / ".join(f"{p['name']}-{p['old_version']}" for p in PACKAGES_CTX)
    new_names = " / ".join(f"{p['name']}-{p['version']}" for p in PACKAGES_CTX)
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs,
                             f"四独立专家包（{old_names}，解压后按 3.1 安装）", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B5 全旧名旧日期→将写入", step_b5(ctx) == "将写入", "")
    raw, tree = _install_doc(dirs, COMPOSITE_NEW, dirs,
                             f"四独立专家包（{new_names}，解压后按 3.1 安装）", [])
    raw = raw.replace("现行形态（2026-01-02）", "现行形态（2026-01-03）")
    tree = ET.fromstring("<root>" + raw + "</root>")
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B5 全新名新日期→跳过", step_b5(ctx) == "已做过将跳过", "")
    partial = " / ".join(f"{p['name']}-{p['old_version']}" for p in PACKAGES_CTX[:3])  # 缺 xgimi
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, f"四独立专家包（{partial}）", [])
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B5 缺包报错", "文档与仓库不一致", lambda: step_b5(ctx))
    #   e. B6 附件区：逐包锚点与幂等
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [p["new_zip"] for p in PACKAGES_CTX])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B6 全部新卡已存在→跳过", step_b6(ctx) == "已做过将跳过", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "", [p["old_zip"] for p in PACKAGES_CTX])
    ctx = _multi_ctx(True, (1, raw, tree))
    check("B6 全旧卡无新卡→将写入", step_b6(ctx) == "将写入", "")
    raw, tree = _install_doc(dirs, COMPOSITE_OLD, dirs, "",
                             [p["old_zip"] for p in PACKAGES_CTX[:3]])  # 缺 xgimi 旧卡
    ctx = _multi_ctx(True, (1, raw, tree))
    _expect_error(check, "B6 旧卡缺失报错", "附件卡片", lambda: step_b6(ctx))
    #   f. A3 总览表：多包版本格写组合版本（捕获 dry-run 的替换对照输出断言）
    changelog_raw = ('<h1 id="ch1">一、当前版本总览（2026-01-02）</h1>'
                     '<table><thead><tr><th><p id="ch2">插件包</p></th><th><p id="ch3">当前版本</p></th>'
                     '<th><p id="ch4">发布日</p></th><th><p id="ch5">形态</p></th>'
                     '<th><p id="ch6">内容摘要</p></th></tr></thead>'
                     '<tbody><tr><td><p id="cb0"><b>业务应用 · 四独立专家包</b></p></td>'
                     f'<td><p id="cb1">{COMPOSITE_OLD}</p></td>'
                     '<td><p id="cb2">2026-01-02</p></td>'
                     '<td><p id="cb3">一域一独立专家</p></td>'
                     '<td><p id="cb4">旧摘要</p></td></tr></tbody></table>')
    ctx = _multi_ctx(True, (1, "<p/>", ET.fromstring("<root><p id='y0'>占位</p></root>")))
    ctx["changelog"] = (1, changelog_raw, ET.fromstring("<root>" + changelog_raw + "</root>"))
    buffer = io.StringIO()  # 捕获 dry-run 打印的替换对照
    with contextlib.redirect_stdout(buffer):
        status = step_a3(ctx)
    check("A3 多包三格有变化→将写入", status == "将写入", status)
    check("A3 版本格写组合版本", COMPOSITE_NEW in buffer.getvalue(), buffer.getvalue()[-220:])


# ===========二、T11 步骤 7 多包定位（子进程）===========
def case_t11(check) -> None:
    """T11 步骤 7 多包（子进程，不碰飞书）：缺一 zip 报错退出 1；四包齐时定位与组合版本日志正确。"""
    with temp_env("pub-t11a-") as env:  # 缺一：打包脚本不产 xgimi
        _setup_multi_tags(env, omit="xgimi-supply-demand-balancer")
        code, out = _run_tool(env.repo, PUBLISH, "--version", "v0.6.1", "--dry-run")
        check("缺一退出码为 1", code == 1, f"退出码={code}\n{out[-300:]}")
        check("报错指名缺失包 zip", "xgimi-supply-demand-balancer-1.1.1.zip" in out, out[-400:])
        check("报错步骤为定位安装包", "定位安装包" in out, "")
    with temp_env("pub-t11b-") as env:  # 四包齐：定位成功、组合版本正确（随后因假文档地址失败属预期）
        _setup_multi_tags(env)
        code, out = _run_tool(env.repo, PUBLISH, "--version", "v0.6.1", "--dry-run")
        check("四包齐时定位安装包日志出现", "====定位安装包====" in out, out[-400:])
        check("日志含全部四个新 zip 名", all(p["new_zip"] in out for p in PACKAGES_CTX), "")
        check("日志含正确组合版本", COMPOSITE_NEW in out, "")
        check("假文档地址使飞书读取失败（证明已越过定位步骤）",
              code == 1 and "飞书发布失败" in out and "定位安装包" not in out.split("====定位安装包====", 1)[1].split("====")[0],
              f"退出码={code}")


# MULTI_STEPS_CASES：本文件用例清单（runner 注册执行）
MULTI_STEPS_CASES = [("T10 多包步骤判断", case_t10), ("T11 步骤7多包定位", case_t11)]
