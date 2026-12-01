"""P4 新包接入零手工的文档步骤用例（T15 区段再生成 / T16 B6 兜底与内容格模板）。

主要 Input：tools/release/release_publish_docs_multi.py 与 release_publish_docs_source.py
的步骤函数；文档快照在本地构造（形态对齐 hub 主文档实测结构：清单表第一格
加粗引导 + 目录清单段、3.1 括号包名清单列表项、现行形态段、「业务应用包：」
h3 分组 + h4 子分组 + 附件卡片）。dry-run 本地判断，全程不调飞书。
主要 Output：check 回调逐断言上报（PASS/FAIL 由主测试运行器统一打印）。
"""

import contextlib
import io
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径（与主测试一致）
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

import release_publish_feishu as feishu
from release_publish_docs import step_b4, step_b5, step_b6
from release_publish_docs_multi import _b1_content_cell_template, _b1_package_cell_multi

# OLD_NAMES / NEW_NAMES：旧集合四包与现集合五包（zenith 为新包，字母序排最后）
OLD_NAMES = ["fnb-inventory-analyst", "mfg-transfer-planner", "launch-poc-advisor",
             "xgimi-supply-demand-balancer"]
NEW_NAMES = OLD_NAMES + ["zenith-demand-scout"]
# OLD_VERSIONS / NEW_VERSIONS：两代 {包名: 版本}（fnb 升版、xgimi 版本不变、zenith 新增）
OLD_VERSIONS = {name: "1.3.0" for name in OLD_NAMES}
NEW_VERSIONS = {"fnb-inventory-analyst": "1.3.1", "mfg-transfer-planner": "1.3.0",
                "launch-poc-advisor": "1.3.0", "xgimi-supply-demand-balancer": "1.1.0",
                "zenith-demand-scout": "0.1.0"}


# ===========一、夹具构造===========
def _source_packages(packages_order: list, new_versions: dict, old_versions: dict) -> list:
    """构造发现形态的 packages 上下文列表（含 is_new 与新包 old_zip=None）。"""
    packages = []  # 现集合上下文（按 packages_order 的有效顺序）
    for name in packages_order:
        is_new = name not in old_versions  # 新包 = 现集合有、旧集合无
        packages.append({
            "name": name, "version": new_versions[name],
            "old_version": None if is_new else old_versions[name],
            "new_zip": f"{name}-{new_versions[name]}.zip",
            "old_zip": None if is_new else f"{name}-{old_versions[name]}.zip",
            "is_new": is_new})
    return packages


def _source_ctx(dry_run: bool, install_snap: tuple, packages: list, old_names: list,
                old_versions: dict, install_cfg: dict, experts: str | None = "无") -> dict:
    """构造发现形态步骤用例的同步上下文（dry_run 只做本地判断，不调飞书）。"""
    return {
        "dry_run": dry_run, "workdir": Path(tempfile.gettempdir()), "config": {"install": install_cfg},
        "changelog_url": "https://fake.example/docx/ChangelogFake",
        "install_url": "https://fake.example/docx/InstallFake",
        "changelog": (1, "<p id=\"x0\">占位</p>", ET.fromstring("<root><p id=\"x0\">占位</p></root>")),
        "install": install_snap,
        "label": "aquilair-business-hub", "version": "v0.9.0", "version_number": "0.9.0",
        "prev_tag": "v0.8.0", "date": "2026-01-03",
        "notes_md": "- 新包接入", "notes_plain": "新包接入",
        "artifacts": [], "package_file": None, "old_package": None, "new_package": None,
        "packages": packages,
        "package_files": {p["name"]: Path(tempfile.gettempdir()) / p["new_zip"] for p in packages},
        "old_names": old_names, "old_versions": old_versions, "experts": experts,
    }


def _source_doc(dir_listing: str, li_text: str, version_cell: str, state_text: str,
                group_figures: list, content_text: str = "旧内容介绍") -> tuple:
    """构造发现形态用例的主文档快照（raw_xml, tree），形态对齐实测正式文档。

    Args:
        dir_listing: 清单表第一格的目录清单段文本（加粗引导 br 之后）。
        li_text: 3.1 安装步骤列表项文本。
        version_cell: 清单表版本格文本。
        state_text: 现行形态段正文（日期固定 2026-01-02，用例 ctx 日期 01-03）。
        group_figures: 「业务应用包：」分组内的附件卡片名列表（h4 之下）。
        content_text: 内容格现有文本。
    Returns:
        (raw_xml, 解析树)。
    """
    figures = "".join(f'<figure id="fig{i}"><source name="{name}"/></figure>'
                      for i, name in enumerate(group_figures))
    raw = ('<p id="i0">Aquilair 插件安装包</p>'
           '<table><thead><tr><th><p id="th1">安装包</p></th><th><p id="th2">版本</p></th>'
           '<th><p id="th3">内容</p></th></tr></thead><tbody><tr>'
           f'<td><p id="tp1"><b>业务应用·四独立专家包</b><br/>{dir_listing}</p></td>'
           f'<td><p id="tv1"><b>{version_cell}</b></p></td>'
           f'<td><p id="tc1">{content_text}</p></td>'
           '</tr></tbody></table>'
           f'<ol><li id="tl1">{li_text}</li></ol>'
           f'<p id="ts1"><b>现行形态（2026-01-02）</b>：{state_text}</p>'
           '<h3 id="h3g">业务应用包：</h3>'
           '<h4 id="h4a">①、餐饮库存：</h4>'
           f'{figures}')
    return raw, ET.fromstring("<root>" + raw + "</root>")


def _state_text(names: list, versions: dict) -> str:
    """拼现行形态段正文（「四独立专家包（包名-版本 / …，解压后按 3.1 节安装）」形态）。"""
    joined = " / ".join(f"{name}-{versions[name]}" for name in names)
    return f"四独立专家包（{joined}，解压后按 3.1 节手工路线安装登记）"


def _dir_listing_text(names: list) -> str:
    """拼目录清单段文本（包名 " / " 连接）。"""
    return " / ".join(names)


def _bracket_text(names: list) -> str:
    """拼 3.1 括号清单列表项文本（实测形态：从源仓库 aquilair-business-hub（…））。"""
    return f"取独立专家包目录：从源仓库 aquilair-business-hub（{' / '.join(names)}）把要装的专家包目录整体放进市场目录"


def _capture_status(check, name: str, expected: str, action) -> str:
    """捕获步骤函数的标准输出并断言返回状态；返回捕获的输出供后续断言。"""
    buffer = io.StringIO()  # 捕获 dry-run 的判断与替换对照输出
    with contextlib.redirect_stdout(buffer):
        status = action()
    check(name, status == expected, f"实得={status} 输出尾={buffer.getvalue()[-160:]}")
    return buffer.getvalue()


def _expect_error(check, name: str, keyword: str, action) -> None:
    """断言 action 抛出含关键字的异常。"""
    try:
        action()
        check(f"{name}抛错", False, "未抛异常")
    except Exception as exc:
        check(f"{name}抛错", keyword in str(exc), f"{type(exc).__name__}: {str(exc)[:160]}")


def _base_install_cfg() -> dict:
    """构造发现形态用例共用的 install 配置（无 profile_template / 分组标题的基座）。"""
    return {
        "table_header": "安装包", "manifest_row_marker": "fnb-inventory-analyst",
        "columns": {"package": 0, "version": 1, "content": 2},
        "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
        "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
        "current_state_prefix": "现行形态（",
        "packages_source": {"dir": "workbuddy/experts-src",
                            "name_template": "{package_name}-{version_number}.zip",
                            "order": list(OLD_NAMES)},
    }


# ===========二、T15 区段再生成===========
def case_t15(check) -> None:
    """T15 B1 目录清单段 / B4 括号清单 / B5 包段的三态与再生成（增包、删包、升版混合）。"""
    install_cfg = _base_install_cfg()
    packages = _source_packages(NEW_NAMES, NEW_VERSIONS, OLD_VERSIONS)  # 现集合五包（zenith 新包）
    old_list = " / ".join(OLD_NAMES)  # 旧四包目录清单（文档现状）
    new_list = " / ".join(NEW_NAMES)  # 现五包目录清单
    #   a. B1 目录清单段：全旧 → 将写入且替换后为五包；全新 → 跳过
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    out = _capture_status(check, "B1 目录清单段全旧→将写入", "将写入",
                          lambda: _b1_package_cell_multi(ctx, cells, install_cfg))
    check("B1 目录清单段替换后为五包", new_list in out, out[-200:])
    raw, tree = _source_doc(new_list, _bracket_text(NEW_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    _capture_status(check, "B1 目录清单段全新→跳过", "已做过将跳过",
                    lambda: _b1_package_cell_multi(ctx, cells, install_cfg))
    #   b. B1 目录清单段唯一性：格内两个段落都含 ≥2 包名 → 报错
    raw = ('<p id="i0">占位</p><table><thead><tr><th><p id="th1">安装包</p></th>'
           '<th><p id="th2">版本</p></th><th><p id="th3">内容</p></th></tr></thead><tbody><tr>'
           f'<td><p id="tp1"><b>业务应用·四独立专家包</b><br/>{old_list}</p>'
           f'<p id="tp2">又一段 {old_list}</p></td>'
           '<td><p id="tv1">v1</p></td><td><p id="tc1">c</p></td>'
           '</tr></tbody></table>')
    tree = ET.fromstring("<root>" + raw + "</root>")
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    _expect_error(check, "B1 目录清单段不唯一", "要求唯一",
                  lambda: _b1_package_cell_multi(ctx, cells, install_cfg))
    #   c. B4 括号清单：全旧 → 将写入替换为五包；全新 → 跳过（走 step_b4 全流程）
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    out = _capture_status(check, "B4 括号清单全旧→将写入", "将写入", lambda: step_b4(ctx))
    check("B4 括号清单替换后含新包名", "zenith-demand-scout" in out, out[-200:])
    raw, tree = _source_doc(old_list, _bracket_text(NEW_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    _capture_status(check, "B4 括号清单全新→跳过", "已做过将跳过", lambda: step_b4(ctx))
    #   d. B5 包段：全旧名旧日期 → 将写入且替换后为五包名-新版本；全新新日期 → 跳过
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    out = _capture_status(check, "B5 全旧名旧日期→将写入", "将写入", lambda: step_b5(ctx))
    check("B5 替换后含五包新版本与日期",
          "zenith-demand-scout-0.1.0" in out and "fnb-inventory-analyst-1.3.1" in out
          and "（2026-01-03）" in out, out[-240:])
    raw = raw.replace("现行形态（2026-01-02）", "现行形态（2026-01-03）")
    raw = re.sub(re.escape(_state_text(OLD_NAMES, OLD_VERSIONS)), _state_text(NEW_NAMES, NEW_VERSIONS), raw)
    tree = ET.fromstring("<root>" + raw + "</root>")
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    _capture_status(check, "B5 全新名新日期→跳过", "已做过将跳过", lambda: step_b5(ctx))
    #   e. B5 删包：旧四包、现三包（xgimi 移除，旧名在区段末尾必须被覆盖）
    keep_names = OLD_NAMES[:3]  # 移除尾部 xgimi
    keep_versions = {name: OLD_VERSIONS[name] for name in keep_names}
    packages_rm = _source_packages(keep_names, keep_versions, OLD_VERSIONS)
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), [])
    ctx = _source_ctx(True, (1, raw, tree), packages_rm, OLD_NAMES, OLD_VERSIONS, install_cfg)
    out = _capture_status(check, "B5 删包→将写入", "将写入", lambda: step_b5(ctx))
    after = out.split("替换后:")[-1]  # 替换后对照文本（可见文本）
    check("B5 删包后不含移除包且为三包连接",
          "xgimi-supply-demand-balancer-1.1.0" not in after
          and " / ".join(f"{n}-{keep_versions[n]}" for n in keep_names) in after, out[-240:])
    #   f. B5 段内无任何包名-版本号 → 报错
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合", "没有包名的段落", [])
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    _expect_error(check, "B5 段内无包名", "不含任何", lambda: step_b5(ctx))


# ===========三、T16 B6 兜底与内容格模板===========
def case_t16(check) -> None:
    """T16 B6 兜底（新包分组末卡 / 非新包报错 / 未配置报错 / 分组无卡报错）与内容格 profile_template。"""
    install_cfg = _base_install_cfg()
    install_cfg["attachment_group_heading"] = "业务应用包："  # B6 兜底锚点分组标题
    install_cfg["profile_template"] = "一域一独立专家：{experts}；支持一键安装链接（见 3.1）"
    group_cards = [f"{name}-1.3.0.zip" for name in OLD_NAMES]  # 分组内旧卡（h4 之下）
    packages = _source_packages(NEW_NAMES, NEW_VERSIONS, OLD_VERSIONS)
    old_list = " / ".join(OLD_NAMES)
    raw, tree = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                            _state_text(OLD_NAMES, OLD_VERSIONS), group_cards)
    #   a. B6 新包兜底：分组有卡 → 将写入，且日志说明改用分组末卡兜底
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg)
    out = _capture_status(check, "B6 新包兜底→将写入", "将写入", lambda: step_b6(ctx))
    check("B6 新包走兜底锚点分支", "改用分组末卡兜底锚点" in out and "zenith-demand-scout" in out, out[-200:])
    #   b. 非新包找不到旧卡 → 维持原报错（分组缺 xgimi 旧卡，xgimi 在现集合且非新包）
    group_no_xgimi = [card for card in group_cards if not card.startswith("xgimi")]
    raw_nx, tree_nx = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                                  _state_text(OLD_NAMES, OLD_VERSIONS), group_no_xgimi)
    packages_no_new = _source_packages(OLD_NAMES, NEW_VERSIONS, OLD_VERSIONS)  # 现集合 = 旧集合
    ctx = _source_ctx(True, (1, raw_nx, tree_nx), packages_no_new, OLD_NAMES, OLD_VERSIONS, install_cfg)
    _expect_error(check, "B6 非新包旧卡缺失", "文档与仓库不一致", lambda: step_b6(ctx))
    #   c. 新包但未配置 attachment_group_heading → 报错指明缺配置
    cfg_no_heading = dict(install_cfg)
    del cfg_no_heading["attachment_group_heading"]
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, cfg_no_heading)
    _expect_error(check, "B6 未配置分组标题", "attachment_group_heading", lambda: step_b6(ctx))
    #   d. 分组无任何卡片 → 报错（现集合仅新包 zenith，避开非新包旧卡缺失先触发）
    raw_empty, tree_empty = _source_doc(old_list, _bracket_text(OLD_NAMES), "旧组合",
                                        _state_text(OLD_NAMES, OLD_VERSIONS), [])
    packages_zenith = _source_packages(["zenith-demand-scout"],
                                       {"zenith-demand-scout": "0.1.0"}, OLD_VERSIONS)
    ctx = _source_ctx(True, (1, raw_empty, tree_empty), packages_zenith, OLD_NAMES, OLD_VERSIONS, install_cfg)
    _expect_error(check, "B6 分组无卡片", "没有任何附件卡片", lambda: step_b6(ctx))
    #   e. 内容格 profile_template：experts 渲染 → 将写入；已等 → 跳过；缺 experts → 报错
    experts_text = "、".join(f"人设{i + 1}·职称{i + 1}" for i in range(len(NEW_NAMES)))  # 模拟渲染文本
    target_text = f"一域一独立专家：{experts_text}；支持一键安装链接（见 3.1）"
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg,
                      experts=experts_text)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    out = _capture_status(check, "内容格模板→将写入", "将写入",
                          lambda: _b1_content_cell_template(ctx, cells, install_cfg))
    check("内容格替换后为渲染文本", target_text in out, out[-200:])
    raw_ready = raw.replace(">旧内容介绍<", f">{target_text}<")
    tree_ready = ET.fromstring("<root>" + raw_ready + "</root>")
    ctx = _source_ctx(True, (1, raw_ready, tree_ready), packages, OLD_NAMES, OLD_VERSIONS, install_cfg,
                      experts=experts_text)
    cells = feishu.table_row_cells(tree_ready, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    _capture_status(check, "内容格已等→跳过", "已做过将跳过",
                    lambda: _b1_content_cell_template(ctx, cells, install_cfg))
    ctx = _source_ctx(True, (1, raw, tree), packages, OLD_NAMES, OLD_VERSIONS, install_cfg, experts=None)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    _expect_error(check, "内容格缺 experts", "experts", lambda: _b1_content_cell_template(ctx, cells, install_cfg))
    #   f. 显式 packages 形态 + profile_template 同样分流（B1 内容格模板与显式形态兼容）
    install_explicit = dict(install_cfg)
    del install_explicit["packages_source"]
    install_explicit["packages"] = [{"manifest": f"workbuddy/experts-src/{name}/plugin.json",
                                     "package_name_template": f"{name}-{{version_number}}.zip"}
                                    for name in OLD_NAMES]
    packages_no_new = _source_packages(OLD_NAMES, NEW_VERSIONS, OLD_VERSIONS)
    ctx = _source_ctx(True, (1, raw, tree), packages_no_new, OLD_NAMES, OLD_VERSIONS,
                      install_explicit, experts=experts_text)
    cells = feishu.table_row_cells(tree, install_cfg["table_header"], install_cfg["manifest_row_marker"])
    out = _capture_status(check, "显式形态内容格模板→将写入", "将写入",
                          lambda: _b1_content_cell_template(ctx, cells, install_explicit))
    check("显式形态内容格替换后为渲染文本", target_text in out, out[-160:])


# ===========四、T17 A2 条目作用域写后确认（P4-R 返工）===========
def case_t17(check) -> None:
    """T17 A2 条目作用域确认：跨条目同名附件确认通过；条目内缺失或字节不符报错。

    用本地 XML 快照 stub 掉 feishu.read_doc 与 insert_attachment_card（不起子进程、
    不调飞书）：同一文档两个条目各带附件区，第二个条目插入与第一个条目同名的附件。
    """
    import release_publish_feishu as feishu
    from release_publish_docs import step_a2
    raw_two = ('<h2 id="h2r">业务应用包记录：</h2>'
               '<h3 id="e1">业务应用包 v0.8.0（2026-11-29）</h3>'
               '<p id="p1">旧要点</p>'
               '<figure id="f1"><source name="fnb-inventory-analyst-1.3.1.zip" size="4"/></figure>'
               '<h3 id="e2">业务应用包 v0.9.0（2026-11-30）</h3>'
               '<p id="p9">新要点</p>')
    state = {"raw": raw_two}  # stub 文档的当前原始 XML（插入后原地更新）
    def fake_read_doc(url: str) -> tuple:
        """返回当前 state 的文档快照三元组（与真实 read_doc 同形）。"""
        tree = ET.fromstring("<root>" + state["raw"] + "</root>")
        return ("rev", state["raw"], tree)
    def fake_insert(url: str, anchor_id: str, file_path: Path, size: str | None = None) -> tuple:
        """在锚点块（本夹具为整行 <p id="…">…</p>）之后插入附件卡片并返回新快照。"""
        card_size = size if size is not None else str(file_path.stat().st_size)
        card = f'<figure id="fx"><source name="{file_path.name}" size="{card_size}"/></figure>'
        state["raw"] = re.sub(r'(<p id="%s">.*?</p>)' % anchor_id, lambda m: m.group(1) + card,
                              state["raw"], count=1)
        return fake_read_doc(url)
    saved = (feishu.read_doc, feishu.insert_attachment_card)  # 原函数引用（finally 恢复）
    feishu.read_doc, feishu.insert_attachment_card = fake_read_doc, fake_insert
    try:
        with tempfile.TemporaryDirectory(prefix="p4-a2-") as tmp:
            artifact = Path(tmp) / "fnb-inventory-analyst-1.3.1.zip"  # 与 v0.8.0 条目同名（跨条目重名）
            artifact.write_bytes(b"fake")  # 4 字节
            ctx = {"dry_run": False, "workdir": Path(tmp), "version": "v0.9.0",
                   "config": {"record": {"title_prefix": "业务应用包"}},
                   "changelog_url": "https://fake.example/docx/ChangelogFake",
                   "artifacts": [artifact], "changelog": fake_read_doc("x")}
            def run_a2() -> str:
                """跑 step_a2 并捕获标准输出（保持夹具不被打印污染）。"""
                buffer = io.StringIO()
                with contextlib.redirect_stdout(buffer):
                    return step_a2(ctx)
            check("T17 跨条目同名附件确认通过", run_a2() == "完成", "")
            check("T17 卡片插入第二个条目 section", 'id="p9">新要点</p><figure' in state["raw"],
                  state["raw"][-200:])
            #   字节不符：stub 插入 size=99 的卡（本地 6 字节）→ 条目内确认报错
            state["raw"] = raw_two
            artifact.write_bytes(b"fake5x")  # 6 字节
            feishu.insert_attachment_card = lambda url, anchor_id, file_path: \
                fake_insert(url, anchor_id, file_path, size="99")
            try:
                _expect_error(check, "T17 字节不符报错", "条目内确认失败", run_a2)
            finally:
                feishu.insert_attachment_card = fake_insert
            #   条目内缺失：stub 假插入（快照不含卡片）→ 确认报错
            state["raw"] = raw_two
            feishu.insert_attachment_card = lambda url, anchor_id, file_path: fake_read_doc(url)
            try:
                _expect_error(check, "T17 条目内缺失报错", "条目内确认失败", run_a2)
            finally:
                feishu.insert_attachment_card = fake_insert
    finally:
        feishu.read_doc, feishu.insert_attachment_card = saved


# P4_CASES：本文件用例清单（主测试运行器注册执行）
P4_CASES = [("T15 区段再生成", case_t15), ("T16 B6 兜底与内容格模板", case_t16),
            ("T17 A2 条目作用域确认", case_t17)]
