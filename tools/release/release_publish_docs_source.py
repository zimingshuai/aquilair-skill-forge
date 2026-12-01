"""packages_source（目录发现）形态的主文档再生成子步与 B6 新包兜底锚点。

用途：install.packages_source（目录发现）形态下三处「包名清单区段」的再生成——
B1 清单表目录清单段、B4 安装步骤括号包名清单、B5「现行形态」包段：定位含
≥2 个发现包名的唯一段落/列表项，把「第一个包名起到最后一个包名止」的区段整体
重写为现集合按有效顺序 " / " 连接（增包 / 删包 / 升版统一适用；幂等：处理前后
相同跳过）；另含 B6 附件区新包无旧版卡片时的兜底锚点定位（attachment_group_
heading 所指 h3 分组内最后一张附件卡片）。显式 packages 形态不使用本模块
（zip 名三态与逐包替换逻辑在 release_publish_docs_multi，其对本模块为局部导入）。

主要 Input：同步上下文字典 ctx（install 配置与最新主文档快照、packages 列表——
每项 name/version/old_version/new_zip/old_zip/is_new；发现形态另有 old_names 与
old_versions 两代集合）。
主要 Output：各子步状态字符串与兜底锚点块 id；正式模式直接写入主文档；
失败抛 ReleasePublishError。
"""

import re

import release_publish_feishu as feishu
from release_publish_docs_multi import (
    DATE_PATTERN,
    ReleasePublishError,
    _plan_or_run,
    _replace_block_confirmed,
    _status,
)

# GROUP_STOP_TAGS：附件 h3 分组的范围边界（到 h1/h2/h3/hr 为止，h4 归分组内）
GROUP_STOP_TAGS = {"h1", "h2", "h3", "hr"}


# ===========一、区段定位与替换纯函数===========
def count_names(text: str, names: list) -> int:
    """统计名字集合在文本中的命中个数（任一出现即计一，不数重复出现）。

    Args:
        text: 待检查的可见文本。
        names: 名字集合（现集合 ∪ 旧集合）。
    Returns:
        命中的名字个数。
    """
    return sum(1 for name in set(names) if name in text)


def find_name_span(text: str, names: list) -> tuple | None:
    """在文本里定位「第一个名字起到最后一个名字止」的区段下标范围。

    Args:
        text: 待搜索文本（XML 或可见文本；名字不含 XML 特殊字符时两者一致）。
        names: 定位用名字集合（长名优先匹配，避免前缀名字互相遮蔽）。
    Returns:
        (start, end) 区段（含头不含尾）；一个名字都没出现返回 None。
    """
    spans = []  # 全部名字出现区间（含同一名字多次出现）
    for name in sorted(set(names), key=len, reverse=True):  # 长名优先占位
        start = 0
        while True:
            index = text.find(name, start)
            if index == -1:
                break
            spans.append((index, index + len(name)))
            start = index + len(name)
    if not spans:
        return None
    return min(s for s, _ in spans), max(e for _, e in spans)


def rewrite_name_span(xml: str, names: list, joined: str, step: str) -> str | None:
    """把块级 XML 中「名字区段」整体替换为 joined 文本（区段不得跨 XML 标签）。

    Args:
        xml: 块级 XML 片段（已去 id）。
        names: 定位用名字集合。
        joined: 现集合按有效顺序的 " / " 连接文本。
        step: 步骤名（报错定位）。
    Returns:
        替换后的 XML；一个名字都没出现返回 None（调用方报文档与仓库不一致）。
    Raises:
        ReleasePublishError: 名字区段内部出现 XML 标签边界（定位失真）时抛出。
    """
    span = find_name_span(xml, names)
    if span is None:
        return None
    start, end = span  # 区段下标（含头不含尾）
    inner = xml[start:end]  # 被替换的区段原文
    if "<" in inner:
        raise ReleasePublishError(
            step, f"包名区段内出现 XML 标签边界，定位失真，需人工核对（区段: {inner[:80]!r}）")
    return xml[:start] + joined + xml[end:]


def _span_names(ctx: dict) -> list:
    """B1/B4 区段定位用名字集合：现集合包名 ∪ 旧集合包名（覆盖移除包残留）。

    Args:
        ctx: 同步上下文（packages 为现集合；old_names 为旧集合发现名）。
    Returns:
        名字列表。
    """
    names = {item["name"] for item in ctx["packages"]}  # 现集合（有效顺序无关）
    names.update(ctx.get("old_names") or [])  # 旧集合（含移除包，保证区段能覆盖残留名）
    return sorted(names)


def _join_current(ctx: dict) -> str:
    """现集合包名按有效顺序以 " / " 连接（B1/B4 区段重写目标文本）。"""
    return " / ".join(item["name"] for item in ctx["packages"])


# ===========二、B1 目录清单段与 B4 括号清单===========
def _b1_dir_listing(ctx: dict, install: dict) -> str:
    """B1 清单表包名格的「目录清单段」再生成子步（仅 packages_source 形态）。

    定位第一格内含 ≥2 个发现包名的唯一段落，把包名区段重写为现集合连接。

    Args:
        ctx: 同步上下文（install 为最新主文档快照）。
        install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一、不含任何发现包名或写入后不符时抛出。
    """
    ctx["_step"] = "B1 清单表·目录清单段"
    column = install["columns"]["package"]  # 包名格列号
    names_all = _span_names(ctx)
    joined = _join_current(ctx)
    cells = feishu.table_row_cells(ctx["install"][2], install["table_header"],
                                   install["manifest_row_marker"])
    hits = [p for p in cells[column].iter("p") if count_names(feishu.visible_text(p), names_all) >= 2]
    paragraph = feishu.unique_in(hits, "第一格内含 ≥2 个发现包名的段落")
    old_xml = feishu.raw_block_xml(ctx["install"][1], "p", paragraph.get("id"))
    new_xml = rewrite_name_span(old_xml, names_all, joined, ctx["_step"])
    if new_xml is None:
        raise ReleasePublishError(ctx["_step"], "段落不含任何发现包名，文档与仓库不一致，需人工核对")
    if new_xml == old_xml:
        return _status(ctx, False, "目录清单已是现集合")

    def _confirm(snapshot) -> bool:
        """重读快照再跑一次区段替换：结果与现状一致（无需再写）即确认。"""
        snap_cells = feishu.table_row_cells(snapshot[2], install["table_header"],
                                            install["manifest_row_marker"])
        snap_hits = [p for p in snap_cells[column].iter("p")
                     if count_names(feishu.visible_text(p), names_all) >= 2]
        if len(snap_hits) != 1:
            return False
        snap_xml = feishu.raw_block_xml(snapshot[1], "p", snap_hits[0].get("id"))
        return rewrite_name_span(snap_xml, names_all, joined, ctx["_step"]) == snap_xml

    return _plan_or_run(ctx, feishu.xml_text(old_xml), feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, _confirm))


def _b4_bracket_listing(ctx: dict) -> str:
    """B4 安装步骤的「括号包名清单」再生成子步（仅 packages_source 形态）。

    定位全文列表项中含 ≥2 个发现包名的唯一项，把包名区段重写为现集合连接。

    Args:
        ctx: 同步上下文（install 为最新主文档快照）。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 列表项不唯一、不含任何发现包名或写入后不符时抛出。
    """
    ctx["_step"] = "B4 安装步骤·括号清单"
    install = ctx["config"]["install"]  # install 配置（定位参数）
    names_all = _span_names(ctx)
    joined = _join_current(ctx)
    hits = [li for li in ctx["install"][2].iter("li")
            if count_names(feishu.visible_text(li), names_all) >= 2]
    item = feishu.unique_in(hits, "含 ≥2 个发现包名的安装步骤列表项")
    old_xml = feishu.raw_block_xml(ctx["install"][1], "li", item.get("id"))
    new_xml = rewrite_name_span(old_xml, names_all, joined, ctx["_step"])
    if new_xml is None:
        raise ReleasePublishError(ctx["_step"], "列表项不含任何发现包名，文档与仓库不一致，需人工核对")
    if new_xml == old_xml:
        return _status(ctx, False, "括号清单已是现集合")

    def _confirm(snapshot) -> bool:
        """重读快照再跑一次区段替换：结果与现状一致（无需再写）即确认。"""
        snap_hits = [li for li in snapshot[2].iter("li")
                     if count_names(feishu.visible_text(li), names_all) >= 2]
        if len(snap_hits) != 1:
            return False
        snap_xml = feishu.raw_block_xml(snapshot[1], "li", snap_hits[0].get("id"))
        return rewrite_name_span(snap_xml, names_all, joined, ctx["_step"]) == snap_xml

    return _plan_or_run(ctx, feishu.xml_text(old_xml), feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, item.get("id"), new_xml, _confirm))


# ===========三、B5 现行形态包段（packages_source 形态）===========
def _b5_current_state_source(ctx: dict, install: dict) -> str:
    """B5 现行形态段（packages_source 形态）：包名-版本号区段整体再生成 + 日期照旧。

    定位段内「第一个包名-版本号起到最后一个包名-版本号止」的区段（定位集合含
    旧集合，覆盖移除包残留），重写为现集合各包「包名-清单版本」连接；增包 / 删包 /
    升版统一适用，幂等（处理前后相同跳过）。

    Args:
        ctx: 同步上下文（old_versions 为旧集合 {包名: 版本}）。
        install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一、不含任何「包名-版本号」、日期形态不符
            或写入后不符时抛出。
    """
    ctx["_step"] = "B5 现行形态段"
    prefix = install["current_state_prefix"]  # 段前缀（含全角左括号）
    paragraph, current_xml = feishu.unique_paragraph(ctx["install"][1], ctx["install"][2], prefix)
    #   定位集合：现集合「包名-版本」∪ 旧集合「包名-旧版本」（含移除包残留）
    name_versions = {f"{item['name']}-{item['version']}" for item in ctx["packages"]}
    name_versions.update(f"{name}-{version}" for name, version in (ctx.get("old_versions") or {}).items())
    joined = " / ".join(f"{item['name']}-{item['version']}" for item in ctx["packages"])
    new_xml = rewrite_name_span(current_xml, sorted(name_versions), joined, ctx["_step"])
    if new_xml is None:
        raise ReleasePublishError(
            ctx["_step"], "现行形态段不含任何「包名-版本号」，文档与仓库不一致，需人工核对")
    new_xml, replaced = re.subn(re.escape(prefix) + DATE_PATTERN + re.escape("）"),
                                prefix + ctx["date"] + "）", new_xml, count=1)
    if replaced != 1:
        raise ReleasePublishError("B5 现行形态段", f"段内找不到「{prefix}YYYY-MM-DD）」形态")
    if new_xml == current_xml:
        return _status(ctx, False, "包名与日期均已最新")
    confirm = lambda snapshot: feishu.unique_paragraph(snapshot[1], snapshot[2], prefix)[1] == new_xml
    return _plan_or_run(ctx, feishu.xml_text(current_xml), feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, confirm))


# ===========四、B6 新包兜底锚点===========
def _b6_fallback_anchor(ctx: dict, install: dict) -> str:
    """B6 新包兜底锚点：attachment_group_heading 分组内最后一张附件卡片的块 id。

    Args:
        ctx: 同步上下文（install 为最新主文档快照；_step 已由调用方设置）。
        install: install 配置（attachment_group_heading 必须已配置）。
    Returns:
        可作插入锚点的块 id。
    Raises:
        ReleasePublishError: 未配置 attachment_group_heading、h3 分组不唯一、
            分组内没有任何附件卡片或末张卡片无块 id 时抛出。
    """
    heading = install.get("attachment_group_heading")  # 分组标题配置（非空字符串）
    if not heading:
        raise ReleasePublishError(
            ctx["_step"], "新包没有上一版本的附件卡片可作锚点，且未配置 "
                          "attachment_group_heading（B6 兜底锚点需要该配置）")
    h3 = feishu.find_unique_heading(ctx["install"][2], "h3", heading)
    blocks = feishu.top_blocks(ctx["install"][2])
    section = feishu.section_range(blocks, blocks.index(h3), GROUP_STOP_TAGS)
    figures = [figure for block in section for figure in block.iter("figure")]  # 分组内全部卡片
    if not figures:
        raise ReleasePublishError(
            ctx["_step"], f"「{heading}」分组内没有任何附件卡片，无法作为新包兜底锚点")
    anchor_id = figures[-1].get("id")  # 最后一张卡片（插入其后成为新的末张）
    if not anchor_id:
        raise ReleasePublishError(ctx["_step"], "分组内最后一张附件卡片没有块 id，无法作锚点")
    return anchor_id
