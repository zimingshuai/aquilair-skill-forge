"""发版同步飞书的业务规则（版本记录文档 A1~A4、主文档 B1~B6、通知 C）。

用途：把一次发版同步到两篇飞书文档并发通知——新版本条目与附件（A1/A2）、
当前版本总览表与标题（A3/A4）、主文档安装包清单表（B1）、更新说明引用块（B2/B3）、
安装步骤与现行形态段（B4/B5）、附件区（B6）、通知（C，身份按配置）。每一步先读
现状再判断，幂等判断只有「已做过，跳过」或「未做过，执行」两种结果，现状与任何
预期不符一律报错；dry_run 模式只做判断与打印（仅调用读接口），不产生任何写入。
文档结构查询与唯一性断言走 release_publish_feishu 的结构原语（抛 FeishuPublishError），
sync_all 在步骤边界统一转译为带步骤名的 ReleasePublishError。
安装包分两种模式：单包模式（无 install.packages）行为不变；多包模式（ctx 带
packages）下 A3 版本格写组合版本、B1 版本格按新旧组合三态、B1 包名格与 B4 按
「逐包旧 zip 名→新 zip 名」三态（全静态跳过 / 逐包替换 / 部分缺失报错）、
B5 逐包替换、B6 逐包锚点插入。

主要 Input：同步上下文字典 ctx（配置、两篇文档地址与当前快照、版本信息、notes、
工件路径、新旧包名、workdir、dry_run 标志；多包模式另有 packages 列表与新旧组合
版本，由 release_publish.py 组装）。
主要 Output：各步骤状态字符串；正式模式直接写入两篇文档并发送通知。
"""

import re
from xml.sax.saxutils import escape

import release_publish_feishu as feishu
# 公共工具与多包分支实现集中在 release_publish_docs_multi（本模块与其单向依赖，
# 无循环导入；ReleasePublishError 等符号经本模块 re-export 保持既有导入路径不变）
from release_publish_docs_multi import (DATE_PATTERN, ReleasePublishError,
                                        _b1_content_cell_template, _b1_package_cell_multi,
                                        _b1_version_cell_multi, _b4_install_step_multi,
                                        _b5_current_state_multi, _b6_attachments_multi,
                                        _plan_or_run, _replace_block_confirmed, _status)

# IDEMPOTENCY_KEY_MAX_LEN：飞书幂等键长度上限（运行时真值校验；配置阶段另有保守预估）
IDEMPOTENCY_KEY_MAX_LEN = 50
# SECTION_STOP_TAGS / ENTRY_STOP_TAGS：明细区与条目的范围切割边界标签
SECTION_STOP_TAGS = {"h1", "h2", "hr"}
ENTRY_STOP_TAGS = {"h1", "h2", "h3", "hr"}


# ===========一、通知幂等键==========
def build_idempotency_key(label: str, version: str) -> str:
    """生成通知幂等键：{label}-{version}。

    Args:
        label: 配置的仓库标识（如 aquilair-ontology-forge）。
        version: 发版标签原文（如 v0.6.1）。
    Returns:
        幂等键字符串。
    """
    return f"{label}-{version}"


# ===========二、版本记录文档同步（A1~A4）==========
def step_a1(ctx: dict) -> str:
    """A1 新条目：明细区插入「### 标题 + 正文」Markdown（幂等：已有条目跳过）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 定位失败或写入后条目无正文块时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "A1 新条目", "changelog"
    record_cfg = ctx["config"]["record"]  # record 配置（组标题、条目前缀）
    marker = f"{record_cfg['title_prefix']} {ctx['version']}（"  # 条目标题前缀
    blocks = feishu.top_blocks(ctx["changelog"][2])
    h2 = feishu.find_unique_heading(ctx["changelog"][2], "h2", record_cfg["group_heading"])
    section = feishu.section_range(blocks, blocks.index(h2), SECTION_STOP_TAGS)
    if any(block.tag == "h3" and feishu.visible_text(block).strip().startswith(marker)
           for block in section):
        return _status(ctx, False, "条目已存在")
    if ctx["dry_run"]:
        return _status(ctx, True)
    entry_title = f"{marker}{ctx['date']}）"  # 条目标题全文
    snapshot = feishu.insert_markdown_after(ctx["changelog_url"], h2.get("id"),
                                            f"### {entry_title}\n\n{ctx['notes_md']}",
                                            ctx["workdir"])
    ctx["changelog"] = snapshot
    #   写后确认：新 h3 必须存在，且其后紧跟正文块（不是标题/分隔线/文档结尾）
    blocks = feishu.top_blocks(snapshot[2])
    next_index = blocks.index(feishu.find_unique_prefixed(
        blocks, marker, expect_tag="h3")) + 1  # 新 h3 的下一块下标
    if next_index >= len(blocks) or blocks[next_index].tag in ENTRY_STOP_TAGS:
        raise ReleasePublishError("A1 新条目", "条目正文未写入")
    return _status(ctx, True)


def step_a2(ctx: dict) -> str:
    """A2 附件：把工件逐个作为附件卡片插到条目正文之后（幂等：条目内同名附件跳过）。

    写后确认与本步骤幂等判断同为条目作用域：只确认本条目 section 内该附件卡片
    存在且字节数一致，不做全文唯一断言（多包模式未升版包 zip 名跨条目重名属固有形态）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 定位失败、锚点无 id、写入或条目内确认失败时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "A2 附件", "changelog"
    record_cfg = ctx["config"]["record"]
    marker = f"{record_cfg['title_prefix']} {ctx['version']}（"
    wrote = False  # 是否发生过写入
    for artifact in ctx["artifacts"]:
        #   每个工件处理前都重读文档（事实 11：插入会改变块序，不能复用旧锚点）
        ctx["changelog"] = feishu.read_doc(ctx["changelog_url"])
        blocks = feishu.top_blocks(ctx["changelog"][2])
        h3_hits = [b for b in blocks if b.tag == "h3"
                   and feishu.visible_text(b).strip().startswith(marker)]
        if not h3_hits:  # A1 产物条目尚未存在：dry-run 跟随 A1 预期判将写入；正式必报错
            if ctx["dry_run"]:
                print(f"[A2 附件] 将写入（{artifact.name}，随 A1 新条目写入）")
                return "将写入"
            raise ReleasePublishError(ctx["_step"], "条目不存在（正式运行时 A1 应已写入）")
        entry = feishu.section_range(blocks, blocks.index(
            feishu.unique_in(h3_hits, "条目标题 h3")), ENTRY_STOP_TAGS)
        if artifact.name in feishu.figures_in(entry):
            print(f"[A2 附件] {'已做过将跳过' if ctx['dry_run'] else '已做过，跳过'}（{artifact.name}）")
            continue
        if ctx["dry_run"]:
            print(f"[A2 附件] 将写入（{artifact.name}）")
            return "将写入"
        anchor = entry[-1] if entry else None  # 锚点：条目内最后一个顶层块
        if anchor is not None and not anchor.get("id") and anchor.tag in ("ul", "ol"):
            anchor = anchor[-1]  # 无 id 列表 → 用最后一个列表项（事实 10：新块落在列表后）
        if anchor is None or not anchor.get("id"):
            raise ReleasePublishError(ctx["_step"], "条目内没有可作锚点的正文块（缺失或无 id）")
        snapshot = feishu.insert_attachment_card(ctx["changelog_url"], anchor.get("id"), artifact)
        ctx["changelog"] = snapshot
        #   写后重读确认（条目作用域，与幂等判断同 scope）：多包模式未升版包 zip 名跨
        #   条目重名属固有形态，不做全文唯一断言——只确认本条目内该卡片存在且字节数一致
        snap_blocks = feishu.top_blocks(snapshot[2])  # 写后快照顶层块（插入后重切条目范围）
        snap_entry = feishu.section_range(snap_blocks, snap_blocks.index(
            feishu.find_unique_prefixed(snap_blocks, marker, expect_tag="h3")), ENTRY_STOP_TAGS)
        hits = [fig for block in snap_entry for fig in block.iter("figure")
                if fig.find("source") is not None and fig.find("source").get("name") == artifact.name]
        if len(hits) != 1 or feishu.attachment_size(hits[0]) != artifact.stat().st_size:
            raise ReleasePublishError("A2 附件",
                                      f"附件 {artifact.name} 上传后条目内确认失败（缺失、不唯一或字节数与本地不一致）")
        print(f"[A2 附件] 写入完成（{artifact.name}）")
        wrote = True
    return ("已做过将跳过" if ctx["dry_run"] else "已做过，跳过") if not wrote else "完成"


def step_a3(ctx: dict) -> str:
    """A3 总览表本体行：更新当前版本、发布日与内容摘要三格（幂等：三格独立判断）。

    多包模式版本格写组合版本（ctx["composite_version"]），单包模式写本次标签。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 定位失败、单元格无段落或写入后确认不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "A3 总览表", "changelog"
    overview = ctx["config"]["overview"]  # overview 配置（表头、行标识、列号）
    version_text = ctx.get("composite_version") or ctx["version"]  # 多包组合版本 / 单包标签
    new_values = {overview["columns"]["version"]: version_text, overview["columns"]["date"]: ctx["date"],
                  overview["columns"]["summary"]: ctx["notes_plain"]}

    def _row_cells(snapshot):
        """定位快照总览表的本体行并返回格列表。"""
        table = feishu.find_unique_table(snapshot[2], overview["table_header"])
        row = feishu.find_unique_row(table, overview["row_label"])
        return [child for child in row if child.tag == "td"]

    cells = _row_cells(ctx["changelog"])
    changes = [(cells[column], new_text) for column, new_text in new_values.items()
               if feishu.visible_text(cells[column]).strip() != new_text]
    if not changes:
        return _status(ctx, False, "三格均为最新")
    for cell, new_text in changes:
        print(f"[A3 总览表] 替换前: {feishu.visible_text(cell).strip()} ／ 替换后: {new_text}")
        if not ctx["dry_run"]:
            first_p = feishu.first_paragraph(cell)  # 原格第一个段落（保留其 align）
            ctx["changelog"] = feishu.replace_block(
                ctx["changelog_url"], first_p.get("id"),
                f"<p{feishu.align_attr(first_p)}>{escape(new_text)}</p>", ctx["workdir"])
    if ctx["dry_run"]:
        return _status(ctx, True)
    #   写后统一重读确认：三格文本必须全部为新值
    cells_now = _row_cells(ctx["changelog"])
    if any(feishu.visible_text(cells_now[c]).strip() != t for c, t in new_values.items()):
        raise ReleasePublishError("A3 总览表", "写入后三格文本未全部变为新值")
    return _status(ctx, True)


def step_a4(ctx: dict) -> str:
    """A4 总览标题：把 h1 里的日期换成本次发版日（幂等：日期相同跳过）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 标题不唯一、形态不符或写入后确认不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "A4 总览标题", "changelog"
    prefix = ctx["config"]["overview"]["title_prefix"]  # 标题前缀（含全角左括号）
    h1 = feishu.find_unique_prefixed(feishu.top_blocks(ctx["changelog"][2]), prefix,
                                     expect_tag="h1")
    title_text = feishu.visible_text(h1).strip()
    matched = re.fullmatch(re.escape(prefix) + f"({DATE_PATTERN})）", title_text)
    if not matched:
        raise ReleasePublishError("A4 总览标题",
                                  f"标题「{title_text}」不是「前缀+YYYY-MM-DD+）」形态")
    if matched.group(1) == ctx["date"]:
        return _status(ctx, False, "日期已是本次发版日")
    new_text = f"{prefix}{ctx['date']}）"  # 新标题（前缀+本次日期+右括号）
    confirm = lambda snapshot: feishu.visible_text(feishu.find_unique_prefixed(
        feishu.top_blocks(snapshot[2]), prefix, expect_tag="h1")).strip() == new_text
    return _plan_or_run(ctx, title_text, new_text, lambda: _replace_block_confirmed(
        ctx, h1.get("id"), f"<h1>{escape(new_text)}</h1>", confirm))


# ===========三、主文档同步（B1~B6）==========
def step_b1(ctx: dict) -> str:
    """B1 清单表本体行：安装包格换包名、版本格换标签、内容格换介绍（逐格幂等）。

    多包模式：包名格与版本格走多包规则（见 _b1_package_cell_multi / _b1_version_cell_multi）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 定位失败、现状与预期不符或写入后确认不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B1 清单表", "install"
    install = ctx["config"]["install"]  # install 配置（表头、行标记、列号、专家介绍）
    cells = feishu.table_row_cells(ctx["install"][2], install["table_header"], install["manifest_row_marker"])
    multi = ctx.get("packages") is not None  # 多包模式标志
    statuses = [_b1_package_cell(ctx, cells, install) if not multi
                else _b1_package_cell_multi(ctx, cells, install),
                _b1_version_cell(ctx, cells, install) if not multi
                else _b1_version_cell_multi(ctx, cells, install),
                _b1_content_cell(ctx, cells, install)]
    if len(set(statuses)) != 1:
        return "将写入" if ctx["dry_run"] else "完成"
    print(f"[B1 清单表] {statuses[0]}")  # 三格一致时补一行汇总（步骤清单完整可读）
    return statuses[0]


def _b1_package_cell(ctx: dict, cells: list, install: dict) -> str:
    """B1 安装包格：旧包名替换为新包名（保留 ✳️ 等原有内容与样式）。

    Args:
        ctx: 同步上下文。cells: 本体行的格列表。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 格内标记段落不唯一或不含新旧包名时抛出。
    """
    ctx["_step"] = "B1 清单表·安装包格"
    column = install["columns"]["package"]  # 安装包格列号
    hits = [p for p in cells[column].iter("p") if install["manifest_row_marker"] in feishu.visible_text(p).strip()]
    paragraph = feishu.unique_in(hits, f"格内含标记「{install['manifest_row_marker']}」的段落")
    text = feishu.visible_text(paragraph).strip()  # 含包名的唯一段落文本
    if ctx["new_package"] in text:
        return _status(ctx, False, "已是新包名")
    if ctx["old_package"] not in text:
        raise ReleasePublishError(ctx["_step"], "文档与仓库不一致，需人工核对（不含旧包名也不含新包名）")
    new_xml = feishu.raw_block_xml(ctx["install"][1], "p", paragraph.get("id")).replace(
        ctx["old_package"], ctx["new_package"])  # 原 XML 去 id 后仅替换包名
    confirm = lambda snapshot: any(ctx["new_package"] in feishu.visible_text(p) for p in
                                   feishu.table_row_cells(snapshot[2], install["table_header"], install["manifest_row_marker"])[column].iter("p"))
    return _plan_or_run(ctx, text, feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, confirm))


def _b1_version_cell(ctx: dict, cells: list, install: dict) -> str:
    """B1 版本格：上一发版标签重写为本次标签（加粗、沿用原 align）。

    Args:
        ctx: 同步上下文。cells: 本体行的格列表。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 现有版本既非本次也非上一发版标签、或写入后不符时抛出。
    """
    ctx["_step"] = "B1 清单表·版本格"
    cell = cells[install["columns"]["version"]]  # 版本格
    text = feishu.visible_text(cell).strip()
    if text == ctx["version"]:
        return _status(ctx, False, "已是本次标签")
    if text != ctx["prev_tag"]:
        raise ReleasePublishError(ctx["_step"], f"版本格文本「{text}」既不是本次标签 {ctx['version']}"
                                  f"也不是上一发版标签 {ctx['prev_tag']}，文档与仓库不一致，需人工核对")
    new_xml = f"<p{feishu.align_attr(feishu.first_paragraph(cell))}><b>{escape(ctx['version'])}</b></p>"
    confirm = lambda snapshot: feishu.visible_text(feishu.table_row_cells(
        snapshot[2], install["table_header"], install["manifest_row_marker"])[install["columns"]["version"]]).strip() == ctx["version"]
    return _plan_or_run(ctx, text, ctx["version"],
                        lambda: _replace_block_confirmed(
                            ctx, feishu.first_paragraph(cell).get("id"), new_xml, confirm))


def _b1_content_cell(ctx: dict, cells: list, install: dict) -> str:
    """B1 内容格：重写为介绍段落（profile_template 渲染 或 <profile_lead><profile_body>）。

    Args:
        ctx: 同步上下文。cells: 本体行的格列表。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 格内无段落或写入后不符时抛出。
    """
    ctx["_step"] = "B1 清单表·内容格"
    if "profile_template" in install:  # 多包可选形态：模板按 {experts} 渲染整段
        return _b1_content_cell_template(ctx, cells, install)
    cell = cells[install["columns"]["content"]]  # 内容格
    target_text = f"{install['profile_lead']}{install['profile_body']}"  # 目标介绍文本
    paragraphs = list(cell.iter("p"))
    if not paragraphs:
        raise ReleasePublishError(ctx["_step"], "内容格内没有任何段落，现状与预期不符")
    text = feishu.visible_text(paragraphs[0]).strip()
    if text == target_text:
        return _status(ctx, False, "已是目标介绍")
    new_xml = (f"<p{feishu.align_attr(paragraphs[0])}><b>{escape(install['profile_lead'])}</b>"
               f"{escape(install['profile_body'])}</p>")
    confirm = lambda snapshot: (lambda ps: bool(ps) and feishu.visible_text(ps[0]).strip() == target_text)(
        list(feishu.table_row_cells(snapshot[2], install["table_header"], install["manifest_row_marker"])[install["columns"]["content"]].iter("p")))
    return _plan_or_run(ctx, text, target_text,
                        lambda: _replace_block_confirmed(ctx, paragraphs[0].get("id"), new_xml, confirm))


def step_b2(ctx: dict) -> str:
    """B2 更新说明：引用块内②段落整块替换为模板渲染结果（幂等：XML 相同跳过）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一或写入后确认不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B2 更新说明", "install"
    install = ctx["config"]["install"]
    paragraph, current_xml = feishu.unique_paragraph(ctx["install"][1], ctx["install"][2], install["note_prefix"], scope_tag="blockquote")
    target_xml = install["note_template"].replace("{version}", ctx["version"]).replace(
        "{notes}", escape(ctx["notes_plain"]))  # 模板渲染（notes 做 XML 转义）
    if current_xml == target_xml:
        return _status(ctx, False, "已是目标内容")
    confirm = lambda snapshot: feishu.unique_paragraph(
        snapshot[1], snapshot[2], install["note_prefix"], scope_tag="blockquote")[1] == target_xml
    return _plan_or_run(ctx, feishu.xml_text(current_xml), feishu.xml_text(target_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), target_xml, confirm))


def step_b3(ctx: dict) -> str:
    """B3 更新说明的日期：引用块内「更新说明（…）」段落换日期（幂等：日期相同跳过）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一、无日期形态或 XML 内无可替换日期时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B3 更新说明日期", "install"
    install = ctx["config"]["install"]
    paragraph, current_xml = feishu.unique_paragraph(ctx["install"][1], ctx["install"][2],
                                                     install["note_heading_prefix"], scope_tag="blockquote")
    matched = re.search(f"（({DATE_PATTERN})）", feishu.visible_text(paragraph))
    if not matched:
        raise ReleasePublishError("B3 更新说明日期", "段落内找不到「（YYYY-MM-DD）」形态")
    if matched.group(1) == ctx["date"]:
        return _status(ctx, False, "日期已是本次发版日")
    new_xml, replaced = re.subn(f"（{DATE_PATTERN}）", f"（{ctx['date']}）", current_xml, count=1)
    if replaced != 1:
        raise ReleasePublishError("B3 更新说明日期", "段落 XML 内找不到可替换的日期")

    def do_replace():
        """整块替换日期段（此步无独立确认口径，替换后快照即为准）。"""
        ctx["install"] = feishu.replace_block(ctx["install_url"], paragraph.get("id"), new_xml, ctx["workdir"])

    return _plan_or_run(ctx, matched.group(1), ctx["date"], do_replace)


def step_b4(ctx: dict) -> str:
    """B4 安装步骤：换安装步骤列表项里的包名（幂等：已含新包名跳过）。

    多包模式走 _b4_install_step_multi（无 install_step_prefix，按包 zip 名定位）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 列表项不唯一、不含新旧包名或写入后不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B4 安装步骤", "install"
    install = ctx["config"]["install"]
    if ctx.get("packages") is not None:
        return _b4_install_step_multi(ctx, install)
    hits = [li for li in ctx["install"][2].iter("li") if feishu.visible_text(li).strip().startswith(install["install_step_prefix"])]
    item = feishu.unique_in(hits, f"文本以「{install['install_step_prefix']}」开头的列表项")
    text = feishu.visible_text(item).strip()  # 唯一命中的安装步骤列表项文本
    if ctx["new_package"] in text:
        return _status(ctx, False, "已含新包名")
    if ctx["old_package"] not in text:
        raise ReleasePublishError(ctx["_step"], "文档与仓库不一致，需人工核对（不含旧包名也不含新包名）")
    new_xml = feishu.raw_block_xml(ctx["install"][1], "li", item.get("id")).replace(
        ctx["old_package"], ctx["new_package"])  # 原 XML 去 id 后仅替换包名
    confirm = lambda snapshot: (lambda items: len(items) == 1 and ctx["new_package"] in feishu.visible_text(items[0]))(
        [li for li in snapshot[2].iter("li") if feishu.visible_text(li).strip().startswith(install["install_step_prefix"])])
    return _plan_or_run(ctx, text, feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, item.get("id"), new_xml, confirm))


def step_b5(ctx: dict) -> str:
    """B5 现行形态段：换包名与「现行形态（…）」日期（幂等：处理前后相同跳过）。

    多包模式走 _b5_current_state_multi（逐包包名-版本号替换）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一、包名与日期形态不符或写入后不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B5 现行形态段", "install"
    if ctx.get("packages") is not None:
        return _b5_current_state_multi(ctx, ctx["config"]["install"])
    prefix = ctx["config"]["install"]["current_state_prefix"]  # 段前缀（含全角左括号）
    paragraph, current_xml = feishu.unique_paragraph(ctx["install"][1], ctx["install"][2], prefix)
    new_xml = current_xml
    if ctx["old_package"] in new_xml:
        new_xml = new_xml.replace(ctx["old_package"], ctx["new_package"])  # 旧包名 → 新包名
    elif ctx["new_package"] not in new_xml:
        raise ReleasePublishError(ctx["_step"], "文档与仓库不一致，需人工核对（不含旧包名也不含新包名）")
    new_xml, replaced = re.subn(re.escape(prefix) + DATE_PATTERN + re.escape("）"),
                                prefix + ctx["date"] + "）", new_xml, count=1)
    if replaced != 1:
        raise ReleasePublishError("B5 现行形态段", f"段内找不到「{prefix}YYYY-MM-DD）」形态")
    if new_xml == current_xml:
        return _status(ctx, False, "包名与日期均已最新")
    confirm = lambda snapshot: feishu.unique_paragraph(snapshot[1], snapshot[2], prefix)[1] == new_xml
    return _plan_or_run(ctx, feishu.xml_text(current_xml), feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, confirm))


def step_b6(ctx: dict) -> str:
    """B6 附件区：把新安装包卡片插到旧包卡片之后（幂等：已有同名卡片跳过）。

    多包模式走 _b6_attachments_multi（逐包检查与插入）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 旧卡片缺失或写入后不符时抛出。
    """
    ctx["_step"], ctx["_doc_key"] = "B6 附件区", "install"
    if ctx.get("packages") is not None:
        return _b6_attachments_multi(ctx)
    if feishu.figure_by_name(ctx["install"][2], ctx["new_package"]):
        return _status(ctx, False, "已有新包附件卡片")
    old_figure = feishu.figure_by_name(ctx["install"][2], ctx["old_package"])
    if old_figure is None:
        raise ReleasePublishError(ctx["_step"], f"找不到旧包「{ctx['old_package']}」的附件卡片，文档与仓库不一致，需人工核对")
    if ctx["dry_run"]:
        return _status(ctx, True)
    snapshot = feishu.insert_attachment_card(ctx["install_url"], old_figure.get("id"), ctx["package_file"])
    ctx["install"] = snapshot
    new_figure = feishu.figure_by_name(snapshot[2], ctx["new_package"])  # 写后重读确认
    if new_figure is None or feishu.attachment_size(new_figure) != ctx["package_file"].stat().st_size:
        raise ReleasePublishError(ctx["_step"], "新附件卡片缺失或字节数与本地文件不一致")
    return _status(ctx, True)


# ===========四、通知与主流程==========
def step_c(ctx: dict) -> str:
    """C 通知：按 message_template 渲染并按配置身份以幂等键发送（dry_run 只打印全文）。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 幂等键超长或发送失败时抛出。
    """
    ctx["_step"] = "C 通知"
    notify_cfg = ctx["config"]["notify"]  # 通知配置（目标类型、目标 id、身份、消息模板）
    values = {"label": ctx["label"], "version": ctx["version"],
              "title": f"{ctx['config']['record']['title_prefix']} {ctx['version']}",
              "version_number": ctx["version_number"], "date": ctx["date"], "notes": ctx["notes_md"],
              "notes_plain": ctx["notes_plain"], "changelog_doc_url": ctx["config"]["changelog_doc_url"],
              "install_doc_url": ctx["config"]["install_doc_url"]}  # 九个占位符取值
    message = notify_cfg["message_template"].format_map(values)  # 模板渲染
    key = build_idempotency_key(ctx["label"], ctx["version"])  # 幂等键
    if len(key) > IDEMPOTENCY_KEY_MAX_LEN:
        raise ReleasePublishError("C 通知", f"幂等键「{key}」超过 {IDEMPOTENCY_KEY_MAX_LEN} 字符")
    if ctx["dry_run"]:
        print(f"[C 通知] 将发送（身份={notify_cfg['identity']} 幂等键={key}）")
        print(f"[C 通知] 通知全文：\n{message}")
        return "将写入"
    print(f"[C 通知] 发送通知（身份={notify_cfg['identity']}，幂等键={key}，目标={notify_cfg['target_type']}:{notify_cfg['target_id']}）")
    feishu.send_notification(notify_cfg["target_type"], notify_cfg["target_id"], message,
                             key, ctx["workdir"], identity=notify_cfg["identity"])
    return _status(ctx, True)


# SYNC_STEPS：固定执行顺序（通知放最后，前面全部完成才发）
SYNC_STEPS = [(step_a1, "A1 新条目"), (step_a2, "A2 附件"), (step_a3, "A3 总览表"), (step_a4, "A4 总览标题"),
              (step_b1, "B1 清单表"), (step_b2, "B2 更新说明"), (step_b3, "B3 更新说明日期"), (step_b4, "B4 安装步骤"),
              (step_b5, "B5 现行形态段"), (step_b6, "B6 附件区"), (step_c, "C 通知")]


def sync_all(ctx: dict) -> list:
    """按固定顺序执行全部同步步骤（A1→…→B6→C），并把结构原语异常转译为步骤异常。

    Args:
        ctx: 同步上下文。
    Returns:
        [(步骤名, 状态), ...] 列表（保持执行顺序）。
    Raises:
        ReleasePublishError: 任一步骤失败即抛出（后续步骤不再执行）。
    """
    results = []  # (步骤名, 状态) 累积列表
    for step_fn, _step_name in SYNC_STEPS:
        try:
            results.append((_step_name, step_fn(ctx)))
        except feishu.FeishuPublishError as exc:
            raise ReleasePublishError(ctx["_step"], str(exc)) from exc  # 原语异常补步骤名
    return results
