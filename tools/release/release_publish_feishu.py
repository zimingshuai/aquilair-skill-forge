"""飞书文档与消息的 lark-cli 调用原语（不含发版业务规则）。

用途：为 release_publish / release_publish_docs 提供与 lark-cli 打交道的全部底层能力——
命令定位与调用封装（退出码 + ok 双重判定）、文档读取（版本号 + 原始 XML + 解析树）、
块可见文本提取、六类唯一性定位、文档结构查询与唯一性断言（范围切割、段落定位、
附件收集、单元格段落等纯结构原语）、原始 XML 配平提取（去 id）、五类写入原语
（内容一律先写临时文件再 @file 传参，写入后自动重读文档）。
身份约定（变更单 P2-C1）：文档读写与附件上传固定用户身份（--as user）；
仅发送通知按配置身份（--as user 或 --as bot，由调用方传入）。

主要 Input：文档地址（doc_url）、锚点/目标块 id、XML 或 Markdown 内容、附件路径、
通知目标与幂等键、内容文件工作目录（workdir，@file 相对路径与附件路径的解析基准）。
主要 Output：文档快照三元组 (revision_id, 原始 XML 字符串, ElementTree 解析树)、
定位到的块元素、发送响应字典；失败一律抛 FeishuPublishError（中文消息，含原始输出片段）。
"""

import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# CONTENT_FILENAME：写入内容临时文件名（位于 workdir，@./ 相对路径引用）
CONTENT_FILENAME = "_publish_content.xml"
# CARD_FILENAME：附件卡片 XML 临时文件名（必须与附件同目录，@./ 相对路径引用附件）
CARD_FILENAME = "_publish_card.xml"
# NOTIFY_FILENAME：通知 Markdown 临时文件名（位于 workdir，@./ 相对路径引用）
NOTIFY_FILENAME = "_publish_notify.md"
# HEADING_TAGS：标题类块标签集合（范围切割与条目校验共用）
HEADING_TAGS = {"h1", "h2", "h3", "h4"}


# ===========一、异常定义与命令封装==========
class FeishuPublishError(Exception):
    """lark-cli 调用或飞书文档操作失败——消息为中文并附原始输出片段，供人工排查。"""


def _cli_path() -> str:
    """定位 lark-cli 可执行文件。

    Returns:
        lark-cli 的完整路径。
    Raises:
        FeishuPublishError: PATH 上找不到 lark-cli 时抛出。
    """
    cli = shutil.which("lark-cli")  # lark-cli 可执行文件路径（PATH 查找）
    if not cli:
        raise FeishuPublishError("找不到 lark-cli 可执行文件（请确认已安装并在 PATH 中）")
    return cli


def _run_cli(args: list, cwd: Path | None = None, identity: str = "user") -> dict:
    """执行 lark-cli 子命令并解析 JSON 响应（身份按调用方指定，默认用户）。

    Args:
        args: lark-cli 参数列表（不含 --as，统一由本函数追加）。
        cwd: 子进程工作目录（@./ 相对路径的解析基准）；None 继承当前目录。
        identity: lark-cli 身份（user 用户 / bot 机器人；文档操作固定 user）。
    Returns:
        解析后的 JSON 字典（要求顶层 ok 为 true）。
    Raises:
        FeishuPublishError: 退出码非零、输出不是 JSON 或 ok 不为 true 时抛出
            （附原始输出前 1500 字符）。
    """
    command = [_cli_path(), *args, "--as", identity]  # 完整命令行（身份按参数）
    result = subprocess.run(command, capture_output=True, cwd=None if cwd is None else str(cwd),
                            text=True, encoding="utf-8", errors="replace")
    raw_output = (result.stdout or "") + "\n" + (result.stderr or "")  # 原始输出（报错附片用）
    if result.returncode != 0:
        raise FeishuPublishError(
            f"lark-cli 调用失败（退出码 {result.returncode}，命令: {' '.join(command[:6])}…）："
            f"{raw_output.strip()[:1500]}")
    try:
        payload = json.loads(result.stdout)  # 成功时 JSON 在标准输出
    except ValueError as exc:
        raise FeishuPublishError(f"lark-cli 输出不是合法 JSON：{exc}；原始输出: {raw_output[:1500]}") from exc
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise FeishuPublishError(f"lark-cli 返回 ok 不为 true：{raw_output.strip()[:1500]}")
    return payload


# ===========二、文档读取与块定位==========
def read_doc(doc_url: str) -> tuple:
    """读取飞书文档全文（--detail full），返回文档快照三元组。

    Args:
        doc_url: 文档地址（URL 或 token）。
    Returns:
        (revision_id 版本号, 原始 XML 字符串, ElementTree 解析树)——解析树外层包 <root>。
    Raises:
        FeishuPublishError: lark-cli 调用失败或响应缺 data.document.content 时抛出。
    """
    payload = _run_cli(["docs", "+fetch", "--doc", doc_url, "--detail", "full"])
    try:
        document = payload["data"]["document"]  # 文档数据节点（content / revision_id / document_id）
        raw_xml = document["content"]  # 良构 DocxXML 原始字符串
    except (KeyError, TypeError) as exc:
        raise FeishuPublishError(f"lark-cli 文档响应缺 data.document.content：{exc}") from exc
    tree = ET.fromstring("<root>" + raw_xml + "</root>")  # 外包 <root> 保证良构可解析
    return document["revision_id"], raw_xml, tree


def visible_text(element) -> str:
    """取块的可见文本（递归拼接全部文本与 tail，<br/> 计作换行）。

    Args:
        element: ElementTree 块元素。
    Returns:
        拼接后的可见文本（不做 strip，由调用方按需处理）。
    """
    parts = []  # 文本片段累积列表（text / tail / 换行）
    def _walk(node) -> None:
        """深度优先拼接节点文本：br 输出换行，其余按 text→子节点→tail 顺序。"""
        if node.tag == "br":
            parts.append("\n")
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            _walk(child)
            if child.tail:
                parts.append(child.tail)
    _walk(element)
    return "".join(parts)


def top_blocks(tree) -> list:
    """取文档顶层块列表（解析树根的直接子元素）。

    Args:
        tree: read_doc 返回的解析树（根为 <root>）。
    Returns:
        顶层块元素列表（保持文档顺序）。
    """
    return list(tree)


def find_unique_heading(tree, tag: str, text: str):
    """按标签与文本完全相等找标题块，要求唯一命中。

    Args:
        tree: 文档解析树。
        tag: 标题标签（h1 / h2 / h3 等）。
        text: 要求完全相等（strip 后比较）的标题文本。
    Returns:
        唯一命中的标题元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出（列出各命中文本）。
    """
    hits = [node for node in tree.iter(tag) if visible_text(node).strip() == text]
    if not hits:
        raise FeishuPublishError(f"找不到文本完全等于「{text}」的 <{tag}> 标题")
    if len(hits) > 1:
        listing = "；".join(visible_text(node).strip()[:60] for node in hits)  # 各命中文本预览
        raise FeishuPublishError(f"文本等于「{text}」的 <{tag}> 标题命中 {len(hits)} 个（要求唯一）：{listing}")
    return hits[0]


def find_unique_prefixed(blocks: list, prefix: str, expect_tag: str | None = None):
    """在给定块范围内找可见文本以某前缀开头的块，要求唯一命中。

    Args:
        blocks: 待搜索的块元素列表（调用方按范围切片传入）。
        prefix: 可见文本（strip 后）的前缀。
        expect_tag: 限定块标签（None 不过滤，如只找 h3 / li / p）。
    Returns:
        唯一命中的块元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出（列出各命中文本）。
    """
    hits = [node for node in blocks
            if (expect_tag is None or node.tag == expect_tag)
            and visible_text(node).strip().startswith(prefix)]
    if not hits:
        raise FeishuPublishError(f"范围内找不到文本以「{prefix}」开头的块"
                                 + (f"（限定 <{expect_tag}>）" if expect_tag else ""))
    if len(hits) > 1:
        listing = "；".join(f"<{node.tag}>{visible_text(node).strip()[:60]}" for node in hits)  # 命中预览
        raise FeishuPublishError(f"文本以「{prefix}」开头的块命中 {len(hits)} 个（要求唯一）：{listing}")
    return hits[0]


def find_unique_table(tree, header_text: str):
    """按表头第一格文本找表格，要求唯一命中。

    Args:
        tree: 文档解析树。
        header_text: 表头第一格要求完全相等（strip 后）的文本。
    Returns:
        唯一命中的 table 元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出（列出各表头文本）。
    """
    hits = []
    for table in tree.iter("table"):
        header_cells = table.findall(".//thead/tr/*")  # 表头行全部格（th）
        if header_cells and visible_text(header_cells[0]).strip() == header_text:
            hits.append(table)
    if not hits:
        raise FeishuPublishError(f"找不到表头第一格为「{header_text}」的表格")
    if len(hits) > 1:
        raise FeishuPublishError(f"表头第一格为「{header_text}」的表格命中 {len(hits)} 个（要求唯一）")
    return hits[0]


def table_body_rows(table) -> list:
    """取表格正文行列表（tbody 内的 tr，不含表头行）。

    Args:
        table: table 元素。
    Returns:
        tr 元素列表（保持文档顺序）。
    """
    return table.findall("./tbody/tr")


def _row_first_cell_text(row, contains_marker: str | None = None) -> str | None:
    """取表格行第一格的匹配文本。

    Args:
        row: tr 元素。
        contains_marker: None 时返回第一格整体可见文本（strip）；给定标记时返回
            第一格内可见文本含该标记的段落文本（无命中段落返回 None）。
    Returns:
        匹配文本或 None。
    """
    cells = [child for child in row if child.tag in ("td", "th")]  # 行内全部格
    if not cells:
        return None
    first_cell = cells[0]  # 行第一格（td 或 th）
    if contains_marker is None:
        return visible_text(first_cell).strip()
    for paragraph in first_cell.iter("p"):
        paragraph_text = visible_text(paragraph).strip()  # 段落可见文本
        if contains_marker in paragraph_text:
            return paragraph_text
    return None


def find_unique_row(table, cell_text: str):
    """在表格正文行里找第一格文本完全相等的行，要求唯一命中。

    Args:
        table: table 元素。
        cell_text: 第一格要求完全相等（strip 后）的文本。
    Returns:
        唯一命中的 tr 元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出（列出各格文本）。
    """
    hits = [row for row in table_body_rows(table)
            if _row_first_cell_text(row) == cell_text]
    if not hits:
        raise FeishuPublishError(f"表格里找不到第一格文本等于「{cell_text}」的行")
    if len(hits) > 1:
        raise FeishuPublishError(f"第一格文本等于「{cell_text}」的行命中 {len(hits)} 个（要求唯一）")
    return hits[0]


def find_unique_row_by_marker(table, marker: str):
    """在表格正文行里找第一格内存在含某标记文本段落的行，要求唯一命中。

    Args:
        table: table 元素。
        marker: 段落文本须包含的标记。
    Returns:
        唯一命中的 tr 元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出（列出各格文本）。
    """
    hits = [row for row in table_body_rows(table)
            if _row_first_cell_text(row, contains_marker=marker) is not None]
    if not hits:
        raise FeishuPublishError(f"表格里找不到第一格内含标记「{marker}」段落的行")
    if len(hits) > 1:
        raise FeishuPublishError(f"第一格内含标记「{marker}」段落的行命中 {len(hits)} 个（要求唯一）")
    return hits[0]


def find_unique_figure(tree, attachment_name: str):
    """按附件名找附件卡片（figure 内 source 的 name 属性），要求唯一命中。

    Args:
        tree: 文档解析树。
        attachment_name: 附件名（精确相等）。
    Returns:
        唯一命中的 figure 元素。
    Raises:
        FeishuPublishError: 零个或多个命中时抛出。
    """
    hits = [figure for figure in tree.iter("figure")
            if figure.find("source") is not None
            and figure.find("source").get("name") == attachment_name]
    if not hits:
        raise FeishuPublishError(f"文档里找不到名为「{attachment_name}」的附件卡片")
    if len(hits) > 1:
        raise FeishuPublishError(f"名为「{attachment_name}」的附件卡片命中 {len(hits)} 个（要求唯一）")
    return hits[0]


def attachment_size(figure) -> int:
    """取附件卡片内 source 的 size 字节数。

    Args:
        figure: figure 元素。
    Returns:
        附件字节数；缺失时返回 -1（调用方按不符处理）。
    """
    source = figure.find("source")  # source 节点（含 name / size / token 属性）
    try:
        return int(source.get("size"))
    except (TypeError, ValueError):
        return -1


# ===========三、文档结构查询与唯一性==========
def unique_in(hits: list, describe: str):
    """唯一性断言原语：命中数必须为 1，零个或多个都抛异常并列出命中情况。

    Args:
        hits: 命中元素列表。
        describe: 命中对象描述（报错消息用）。
    Returns:
        唯一命中的元素。
    Raises:
        FeishuPublishError: 命中数不为 1 时抛出（列出各命中预览）。
    """
    if len(hits) == 1:
        return hits[0]
    listing = "；".join(f"<{node.tag}>{visible_text(node).strip()[:50]}" for node in hits)
    suffix = f"：{listing}" if hits else "（找不到任何命中）"
    raise FeishuPublishError(f"{describe}命中 {len(hits)} 个（要求唯一）{suffix}")


def section_range(blocks: list, start_index: int, stop_tags: set) -> list:
    """取起始块之后、首个边界标签之前的顶层块范围。

    Args:
        blocks: 顶层块列表。start_index: 起始块（含）下标。stop_tags: 边界标签集合。
    Returns:
        范围块列表（不含起始块与边界块）。
    """
    from itertools import takewhile  # 局部导入：仅此原语使用
    return list(takewhile(lambda block: block.tag not in stop_tags, blocks[start_index + 1:]))


def figures_in(blocks: list) -> set:
    """收集块范围内全部附件名集合。

    Args:
        blocks: 块元素列表。
    Returns:
        {附件名, ...}。
    """
    names = set()  # 已有附件名集合（iter 含块自身，顶层 figure 卡片同样收集）
    for block in blocks:
        for source in block.iter("source"):
            if source.get("name"):
                names.add(source.get("name"))
    return names


def unique_paragraph(raw_xml: str, tree, prefix: str, scope_tag: str | None = None) -> tuple:
    """按可见文本前缀找唯一段落并返回（段落, 去 id 的原始 XML）。

    Args:
        raw_xml: 文档原始 XML。tree: 文档解析树。
        prefix: 段落可见文本前缀。scope_tag: 限定容器标签（blockquote 只搜引用块；None 全文）。
    Returns:
        (p 元素, 去 id 的原始 XML)。
    Raises:
        FeishuPublishError: 零个或多个命中、或原始 XML 提取失败时抛出。
    """
    containers = tree.iter(scope_tag) if scope_tag else (tree,)  # 搜索范围容器
    hits = [p for container in containers for p in container.iter("p")
            if visible_text(p).strip().startswith(prefix)]
    paragraph = unique_in(hits, f"文本以「{prefix}」开头的段落")
    return paragraph, raw_block_xml(raw_xml, "p", paragraph.get("id"))


def figure_by_name(tree, name: str):
    """按附件名找卡片（0 个返回 None，多个按唯一性断言报错）。

    Args:
        tree: 文档解析树。name: 附件名。
    Returns:
        唯一命中的 figure 元素或 None。
    Raises:
        FeishuPublishError: 命中多个时抛出。
    """
    hits = [fig for fig in tree.iter("figure")
            if fig.find("source") is not None and fig.find("source").get("name") == name]
    return unique_in(hits, f"附件卡片「{name}」") if hits else None


def table_row_cells(tree, header_text: str, marker: str) -> list:
    """按表头文本找表格，再按第一格内含标记的段落定位唯一正文行，返回格列表。

    Args:
        tree: 文档解析树。header_text: 表头第一格文本。
        marker: 第一格段落文本须包含的标记。
    Returns:
        本体行的 td 元素列表。
    Raises:
        FeishuPublishError: 表格或行不唯一时抛出。
    """
    table = find_unique_table(tree, header_text)
    row = find_unique_row_by_marker(table, marker)
    return [child for child in row if child.tag == "td"]


def first_paragraph(cell):
    """取表格单元格第一个段落。

    Args:
        cell: td/th 元素。
    Returns:
        第一个 p 元素。
    Raises:
        FeishuPublishError: 单元格内没有段落时抛出。
    """
    paragraph = next(cell.iter("p"), None)  # 第一个段落
    if paragraph is None:
        raise FeishuPublishError("单元格内没有任何段落，现状与预期不符")
    return paragraph


def align_attr(paragraph) -> str:
    """取段落 align 属性并拼成 XML 属性串（无 align 返回空串）。

    Args:
        paragraph: p 元素。
    Returns:
        如 ' align="center"' 或 ''。
    """
    align = paragraph.get("align")  # 段落对齐属性（center 等）
    return f' align="{align}"' if align else ""


def xml_text(xml_snippet: str) -> str:
    """从 XML 片段提取可见文本（strip 后），对照打印与文本比较共用。

    Args:
        xml_snippet: 块级 XML 片段。
    Returns:
        可见文本。
    """
    return visible_text(ET.fromstring("<root>" + xml_snippet + "</root>")).strip()


# ===========四、原始 XML 提取==========
def _skip_to_tag_end(raw_xml: str, index: int) -> int:
    """从 '<' 处扫描到本标签的结束 '>' 之后（正确跳过属性值内引号包裹的 '>'）。

    Args:
        raw_xml: 原始 XML 字符串。
        index: '<' 所在下标。
    Returns:
        结束 '>' 的下一位下标。
    Raises:
        FeishuPublishError: XML 在标签内被截断时抛出。
    """
    quote = None  # 当前属性值引号字符（'"' 或 "'"；None 表示不在引号内）
    while index < len(raw_xml):
        ch = raw_xml[index]  # 当前字符
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == ">":
            return index + 1
        index += 1
    raise FeishuPublishError("原始 XML 在标签内部被截断，无法完成扫描")


def _is_tag_at(raw_xml: str, index: int, tag: str, closing: bool) -> bool:
    """判断 raw_xml[index] 起是否为目标标签（开或闭）且边界成立。

    Args:
        raw_xml: 原始 XML 字符串。
        index: 待判断下标（须指向 '<'）。
        tag: 目标标签名。
        closing: True 判断闭标签 </tag>，False 判断开标签 <tag>。
    Returns:
        边界成立返回 True（标签名后必须是空白、'>' 或 '/'）。
    """
    prefix = "</" if closing else "<"
    if not raw_xml.startswith(prefix + tag, index):
        return False
    next_ch = raw_xml[index + len(prefix) + len(tag)]  # 标签名后的第一个字符
    return next_ch.isspace() or next_ch in (">", "/")


def raw_block_xml(raw_xml: str, tag: str, block_id: str) -> str:
    """按块 id 从原始 XML 里配平截取该块 XML，并去掉其中全部 id 属性。

    Args:
        raw_xml: 文档原始 XML 字符串（read_doc 返回）。
        tag: 块标签名（如 p / li / h1）。
        block_id: 块的 id 属性值。
    Returns:
        该块完整 XML 片段（已去掉全部 id="…" 属性，可直接用于 block_replace 回写）。
    Raises:
        FeishuPublishError: 找不到起始块或配平扫描未闭合时抛出。
    """
    start = raw_xml.find(f'<{tag} id="{block_id}"')
    if start == -1:
        raise FeishuPublishError(f"原始 XML 里找不到 <{tag} id=\"{block_id}\"> 的起始位置")
    depth = 0  # 同名标签嵌套深度（起始开标签计入）
    index = start  # 扫描游标
    while index < len(raw_xml):
        if raw_xml[index] != "<":
            index += 1
            continue
        if _is_tag_at(raw_xml, index, tag, closing=True):
            index = _skip_to_tag_end(raw_xml, index)
            depth -= 1
            if depth == 0:
                snippet = raw_xml[start:index]  # 配平完成的完整块片段
                return re.sub(r'\s+id="[^"]*"', "", snippet)  # 去掉全部 id 属性
            continue
        if _is_tag_at(raw_xml, index, tag, closing=False):
            end = _skip_to_tag_end(raw_xml, index)
            if not raw_xml[index:end].rstrip(">").endswith("/"):
                depth += 1  # 非自闭合开标签深度加一（自闭合不增）
            index = end
            continue
        index = _skip_to_tag_end(raw_xml, index)  # 子标签（b / br / code 等）整体跳过
    raise FeishuPublishError(f"<{tag} id=\"{block_id}\"> 配平扫描到文档末尾仍未闭合")


# ===========五、写入原语==========
def _write_content_file(workdir: Path, filename: str, text: str) -> None:
    """把写入内容写到 workdir 下的临时文件（UTF-8 无 BOM，供 --content @./ 传参）。

    Args:
        workdir: 工作目录（@./ 相对路径与附件路径的解析基准）。
        filename: 内容文件名。
        text: 文件文本内容。
    Raises:
        FeishuPublishError: 目录不存在或写入失败时抛出。
    """
    if not workdir.is_dir():
        raise FeishuPublishError(f"内容文件工作目录不存在：{workdir}")
    (workdir / filename).write_text(text, encoding="utf-8", newline="")


def _update_command(doc_url: str, command: str, block_id: str, content_file: str,
                    doc_format: str) -> list:
    """构造 docs +update 的完整参数列表。

    Args:
        doc_url: 文档地址。
        command: 更新命令（block_insert_after / block_replace）。
        block_id: 目标块 id（锚点或被替换块）。
        content_file: 内容文件名（@./ 相对路径）。
        doc_format: 内容格式（xml / markdown）。
    Returns:
        参数列表（不含 --as，由 _run_cli 统一追加）。
    """
    return ["docs", "+update", "--doc", doc_url, "--command", command,
            "--block-id", block_id, "--content", "@./" + content_file,
            "--doc-format", doc_format]


def insert_xml_after(doc_url: str, anchor_block_id: str, xml_text: str,
                     workdir: Path) -> tuple:
    """在锚点块之后插入 XML 块（内容文件传参），写后重读文档。

    Args:
        doc_url: 文档地址。
        anchor_block_id: 锚点块 id。
        xml_text: 待插入的 XML 文本。
        workdir: 内容文件工作目录。
    Returns:
        写入后重读的文档快照 (revision_id, raw_xml, tree)。
    Raises:
        FeishuPublishError: lark-cli 调用失败或重读失败时抛出。
    """
    _write_content_file(workdir, CONTENT_FILENAME, xml_text)
    _run_cli(_update_command(doc_url, "block_insert_after", anchor_block_id,
                             CONTENT_FILENAME, "xml"), cwd=workdir)
    return read_doc(doc_url)


def insert_markdown_after(doc_url: str, anchor_block_id: str, markdown_text: str,
                          workdir: Path) -> tuple:
    """在锚点块之后插入 Markdown 多块（内容文件传参），写后重读文档。

    Args:
        doc_url: 文档地址。
        anchor_block_id: 锚点块 id。
        markdown_text: 待插入的 Markdown 文本（可含「### 标题 + 空行 + 列表」多块）。
        workdir: 内容文件工作目录。
    Returns:
        写入后重读的文档快照 (revision_id, raw_xml, tree)。
    Raises:
        FeishuPublishError: lark-cli 调用失败或重读失败时抛出。
    """
    _write_content_file(workdir, CONTENT_FILENAME, markdown_text)
    _run_cli(_update_command(doc_url, "block_insert_after", anchor_block_id,
                             CONTENT_FILENAME, "markdown"), cwd=workdir)
    return read_doc(doc_url)


def replace_block(doc_url: str, block_id: str, xml_text: str, workdir: Path) -> tuple:
    """整块替换目标块（内容文件传参，内容不带 id），写后重读文档。

    Args:
        doc_url: 文档地址。
        block_id: 被替换块的 id。
        xml_text: 替换后的 XML 文本（不含 id 属性）。
        workdir: 内容文件工作目录。
    Returns:
        写入后重读的文档快照 (revision_id, raw_xml, tree)。
    Raises:
        FeishuPublishError: lark-cli 调用失败或重读失败时抛出。
    """
    _write_content_file(workdir, CONTENT_FILENAME, xml_text)
    _run_cli(_update_command(doc_url, "block_replace", block_id,
                             CONTENT_FILENAME, "xml"), cwd=workdir)
    return read_doc(doc_url)


def insert_attachment_card(doc_url: str, anchor_block_id: str, file_path: Path) -> tuple:
    """在锚点块之后插入附件卡片（卡片 XML 写到附件所在目录，以其为 lark-cli 的 cwd）。

    Args:
        doc_url: 文档地址。
        anchor_block_id: 锚点块 id。
        file_path: 附件文件路径（卡片 @./ 相对路径与其同目录解析，即 lark-cli 的 cwd）。
    Returns:
        写入后重读的文档快照 (revision_id, raw_xml, tree)。
    Raises:
        FeishuPublishError: 调用失败或重读失败时抛出。
    """
    from xml.sax.saxutils import escape  # 属性值转义（文件名按属性转义）
    card_dir = file_path.parent.resolve()  # 卡片 XML 与附件的共同目录（lark-cli 的 cwd）
    file_name = file_path.name  # 附件文件名（卡片显示名与上传路径同名）
    safe_name = escape(file_name, {'"': "&quot;"})  # 属性值转义后的文件名
    card_xml = (f'<figure view-type="Card"><source path="@./{safe_name}" '
                f'name="{safe_name}"/></figure>')
    _write_content_file(card_dir, CARD_FILENAME, card_xml)
    _run_cli(_update_command(doc_url, "block_insert_after", anchor_block_id,
                             CARD_FILENAME, "xml"), cwd=card_dir)
    return read_doc(doc_url)


def send_notification(target_type: str, target_id: str, markdown_text: str,
                      idempotency_key: str, workdir: Path, identity: str) -> dict:
    """发送 Markdown 通知（身份按配置，幂等键防重发）。

    Args:
        target_type: 通知目标类型（chat → --chat-id；user → --user-id）。
        target_id: 目标 id（oc_… / ou_…）。
        markdown_text: 通知 Markdown 全文。
        idempotency_key: 幂等键（≤50 字符；同键重发返回同一条消息）。
        workdir: 通知内容文件工作目录。
        identity: 发送身份（user / bot，来自配置 notify.identity）。
    Returns:
        发送响应 JSON 字典（含消息 id 等）。
    Raises:
        FeishuPublishError: 目标类型、身份非法或 lark-cli 调用失败时抛出。
    """
    if target_type not in ("chat", "user"):
        raise FeishuPublishError(f"通知目标类型只能是 chat 或 user（实为 {target_type}）")
    if identity not in ("user", "bot"):
        raise FeishuPublishError(f"通知发送身份只能是 user 或 bot（实为 {identity}）")
    _write_content_file(workdir, NOTIFY_FILENAME, markdown_text)
    target_flag = "--chat-id" if target_type == "chat" else "--user-id"  # 目标参数名
    return _run_cli(["im", "+messages-send", target_flag, target_id,
                     "--markdown", "@./" + NOTIFY_FILENAME,
                     "--idempotency-key", idempotency_key], cwd=workdir, identity=identity)


# ===========六、模块调试入口==========
if __name__ == "__main__":
    # demo_doc：人工观察用的演示文档地址（运行时以命令行第一个参数覆盖）
    demo_doc = sys.argv[1] if len(sys.argv) > 1 else ""
    if demo_doc:
        revision, raw, root = read_doc(demo_doc)
        print(f"版本号: {revision}｜顶层块数: {len(top_blocks(root))}｜XML 字节数: {len(raw)}")
    else:
        print("用法: python release_publish_feishu.py <文档地址>")
