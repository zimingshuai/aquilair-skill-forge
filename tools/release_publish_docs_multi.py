"""发版同步飞书的步骤公共工具与多包步骤实现（B1/B4/B5/B6 的多包分支）。

用途：承载发版同步的业务异常与公共工具（ReleasePublishError / DATE_PATTERN /
_status / _plan_or_run / _replace_block_confirmed——单包与多包两套步骤共用，
release_publish_docs 反向导入），以及 install.packages 多包模式下的主文档同步
规则——B1 包名格与 B4 列表项按「逐包旧 zip 名→新 zip 名」三态（全静态跳过 /
逐包替换 / 部分缺失报错）、B1 版本格按新旧组合三态、B5 逐包以「包名-版本号」
为基准替换并更新日期、B6 逐包以该包旧版卡片为锚插入；由 release_publish_docs
的步骤入口按 ctx["packages"] 分流调用（本模块不依赖任何 release_publish* 模块，
无循环导入）。

主要 Input：同步上下文字典 ctx（两篇文档地址与当前快照、版本信息、workdir、
dry_run 标志；多包模式另有 packages 列表、package_files、新旧组合版本）与
install 配置。
主要 Output：各步骤状态字符串与公共异常；正式模式直接写入主文档。
"""

import re
from xml.sax.saxutils import escape

import release_publish_feishu as feishu

# DATE_PATTERN：日期正则（YYYY-MM-DD），A4/B3/B5 的日期形态校验共用
DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"


# ===========一、业务异常与公共工具===========
class ReleasePublishError(Exception):
    """发版同步失败——携带步骤名，主流程按「步骤=…；原因=…」原样打印。

    Input:
        step: 步骤名（如 A1 新条目）。
        reason: 中文失败原因。
    """

    def __init__(self, step: str, reason: str):
        super().__init__(f"步骤={step}；原因={reason}")
        self.step = step  # 步骤名（失败日志定位用）
        self.reason = reason  # 失败原因（中文）


def _status(ctx: dict, will_write: bool, skip_detail: str = "") -> str:
    """按 dry_run 与判断结果打印一行状态并返回状态字。

    Args:
        ctx: 同步上下文（取 dry_run 与当前步骤名）。
        will_write: True 需写入；False 已做过跳过。skip_detail: 跳过原因。
    Returns:
        状态字符串（dry_run: 将写入/已做过将跳过；正式: 完成/已做过，跳过）。
    """
    status = ("将写入" if ctx["dry_run"] else "完成") if will_write else \
             ("已做过将跳过" if ctx["dry_run"] else "已做过，跳过")
    print(f"[{ctx['_step']}] {status}" + (f"（{skip_detail}）" if skip_detail else ""))
    return status


def _plan_or_run(ctx: dict, before: str, after: str, execute) -> str:
    """打印替换对照并分流：dry-run 只打印判断，正式执行写入。

    Args:
        ctx: 同步上下文（ctx["_step"] 为步骤名）。before/after: 替换前后对照文本。
        execute: 正式模式的写入动作（无参可调用）。
    Returns:
        状态字符串。
    """
    print(f"[{ctx['_step']}] 替换前: {before} ／ 替换后: {after}")
    if not ctx["dry_run"]:
        execute()
    return _status(ctx, True)


def _replace_block_confirmed(ctx: dict, block_id: str, new_xml: str, ok_now) -> None:
    """整块替换并重读确认：谓词 ok_now(新快照) 为假即报错。

    Args:
        ctx: 同步上下文。block_id: 被替换块 id。new_xml: 替换后 XML（不含 id）。
        ok_now: 确认谓词 (snapshot) -> bool。
    Raises:
        ReleasePublishError: 替换后谓词不成立时抛出。
    """
    doc_key = ctx["_doc_key"]  # 当前文档键名（changelog / install）
    snapshot = feishu.replace_block(ctx[f"{doc_key}_url"], block_id, new_xml, ctx["workdir"])
    ctx[doc_key] = snapshot
    if not ok_now(snapshot):
        raise ReleasePublishError(ctx["_step"], "写入后重读确认不符")


# ===========二、多包三态公共判定===========
def _b1_zip_cell_states(ctx: dict, text: str) -> list:
    """对一段格/列表项文本逐包判断旧新 zip 名出现情况（多包三态规则的公共判定）。

    Args:
        ctx: 同步上下文（取 packages 列表）。
        text: 待判断的可见文本。
    Returns:
        逐包状态列表（"new" 已是新名 / "old" 含旧名待替换 / "absent" 两名都不在）。
    """
    states = []  # 逐包状态（与 ctx["packages"] 顺序一致）
    for package in ctx["packages"]:
        if package["new_zip"] in text:
            states.append("new")
        elif package["old_zip"] in text:
            states.append("old")
        else:
            states.append("absent")
    return states


# ===========三、B1 清单表多包格===========
def _b1_package_cell_multi(ctx: dict, cells: list, install: dict) -> str:
    """B1 安装包格（多包）：逐包旧 zip 名→新 zip 名三态（全静态跳过 / 替换 / 部分缺失报错）。

    Args:
        ctx: 同步上下文。cells: 本体行的格列表。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 格内标记段落不唯一、部分包两名都缺失或写入后不符时抛出。
    """
    ctx["_step"] = "B1 清单表·安装包格"
    column = install["columns"]["package"]  # 安装包格列号
    hits = [p for p in cells[column].iter("p") if install["manifest_row_marker"] in feishu.visible_text(p).strip()]
    paragraph = feishu.unique_in(hits, f"格内含标记「{install['manifest_row_marker']}」的段落")
    text = feishu.visible_text(paragraph).strip()  # 含包名的唯一段落文本
    states = _b1_zip_cell_states(ctx, text)
    if all(state == "absent" for state in states):
        return _status(ctx, False, "静态格（不含任何包 zip 名）")
    if "absent" in states:
        missing = "、".join(package["name"] for package, state in zip(ctx["packages"], states)
                            if state == "absent")  # 两名都缺失的包
        raise ReleasePublishError(
            ctx["_step"], f"格内只含部分包的 zip 名，缺 {missing} 的旧名与新名，"
                          f"文档与仓库不一致，需人工核对")
    if all(state == "new" for state in states):
        return _status(ctx, False, "已是新包名")
    new_xml = feishu.raw_block_xml(ctx["install"][1], "p", paragraph.get("id"))
    for package in ctx["packages"]:  # 逐包替换（旧名 ≠ 新名才需要动）
        if package["old_zip"] != package["new_zip"]:
            new_xml = new_xml.replace(package["old_zip"], package["new_zip"])

    def _row_package_text(snapshot) -> str:
        """重读快照并返回安装包格含标记段落的可见文本（确认谓词的数据源）。"""
        row_cells = feishu.table_row_cells(snapshot[2], install["table_header"],
                                           install["manifest_row_marker"])
        cell_hits = [p for p in row_cells[column].iter("p")
                     if install["manifest_row_marker"] in feishu.visible_text(p).strip()]
        return feishu.visible_text(feishu.unique_in(
            cell_hits, f"格内含标记「{install['manifest_row_marker']}」的段落")).strip()

    confirm = lambda snapshot: all(state == "new"
                                   for state in _b1_zip_cell_states(ctx, _row_package_text(snapshot)))
    return _plan_or_run(ctx, text, feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, confirm))


def _b1_version_cell_multi(ctx: dict, cells: list, install: dict) -> str:
    """B1 版本格（多包）：等于新组合跳过、等于旧组合重写、其他报错。

    Args:
        ctx: 同步上下文。cells: 本体行的格列表。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 现有文本既非新组合也非旧组合、或写入后不符时抛出。
    """
    ctx["_step"] = "B1 清单表·版本格"
    cell = cells[install["columns"]["version"]]  # 版本格
    text = feishu.visible_text(cell).strip()
    if text == ctx["composite_version"]:
        return _status(ctx, False, "已是本次组合版本")
    if text != ctx["old_composite_version"]:
        raise ReleasePublishError(
            ctx["_step"], f"版本格文本「{text}」既不是本次组合版本 {ctx['composite_version']}"
                          f"也不是上一发版组合 {ctx['old_composite_version']}，文档与仓库不一致，需人工核对")
    new_xml = (f"<p{feishu.align_attr(feishu.first_paragraph(cell))}>"
               f"<b>{escape(ctx['composite_version'])}</b></p>")
    confirm = lambda snapshot: feishu.visible_text(feishu.table_row_cells(
        snapshot[2], install["table_header"], install["manifest_row_marker"])[install["columns"]["version"]]).strip() == ctx["composite_version"]
    return _plan_or_run(ctx, text, ctx["composite_version"],
                        lambda: _replace_block_confirmed(
                            ctx, feishu.first_paragraph(cell).get("id"), new_xml, confirm))


# ===========四、B4 安装步骤多包===========
def _b4_install_step_multi(ctx: dict, install: dict) -> str:
    """B4 安装步骤（多包）：按包 zip 名定位列表项并套用包名格三态（与 B1 包名格同一规则）。

    多包模式无 install_step_prefix——定位改为「全文列表项中含任一包旧/新 zip 名」：
    零命中视为静态跳过；多命中报唯一性错误；单命中在其内逐包三态判断。

    Args:
        ctx: 同步上下文。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 列表项多命中、部分包两名都缺失或写入后不符时抛出。
    """
    ctx["_step"] = "B4 安装步骤"

    def _package_items(snapshot) -> list:
        """收集快照里含任一包旧/新 zip 名的列表项（定位与写后确认共用）。"""
        return [li for li in snapshot[2].iter("li")
                if any(package["new_zip"] in feishu.visible_text(li)
                       or package["old_zip"] in feishu.visible_text(li)
                       for package in ctx["packages"])]

    hits = _package_items(ctx["install"])
    if not hits:
        return _status(ctx, False, "静态（列表项不含任何包 zip 名）")
    item = feishu.unique_in(hits, "含包 zip 名的安装步骤列表项")
    text = feishu.visible_text(item).strip()
    states = _b1_zip_cell_states(ctx, text)
    if "absent" in states:
        missing = "、".join(package["name"] for package, state in zip(ctx["packages"], states)
                            if state == "absent")  # 两名都缺失的包
        raise ReleasePublishError(
            ctx["_step"], f"列表项只含部分包的 zip 名，缺 {missing} 的旧名与新名，"
                          f"文档与仓库不一致，需人工核对")
    if all(state == "new" for state in states):
        return _status(ctx, False, "已含新包名")
    new_xml = feishu.raw_block_xml(ctx["install"][1], "li", item.get("id"))
    for package in ctx["packages"]:  # 逐包替换（旧名 ≠ 新名才需要动）
        if package["old_zip"] != package["new_zip"]:
            new_xml = new_xml.replace(package["old_zip"], package["new_zip"])
    confirm = lambda snapshot: (lambda items: len(items) == 1 and all(
        state == "new" for state in _b1_zip_cell_states(ctx, feishu.visible_text(items[0]))))(
        _package_items(snapshot))
    return _plan_or_run(ctx, text, feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, item.get("id"), new_xml, confirm))


# ===========五、B5 现行形态段多包===========
def _b5_current_state_multi(ctx: dict, install: dict) -> str:
    """B5 现行形态段（多包）：逐包替换「包名-版本号」并更新日期（前后相同跳过）。

    替换基准为「包名-版本号」（不带 .zip 后缀）——以实测文档为准：现行形态段内
    四独立专家包列的是带版本号的名字（fnb-inventory-analyst-1.3.0），无 .zip 后缀。

    Args:
        ctx: 同步上下文。install: install 配置。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 段落不唯一、某包两名都缺失、日期形态不符或写入后不符时抛出。
    """
    ctx["_step"] = "B5 现行形态段"
    prefix = install["current_state_prefix"]  # 段前缀（含全角左括号）
    paragraph, current_xml = feishu.unique_paragraph(ctx["install"][1], ctx["install"][2], prefix)
    new_xml = current_xml
    for package in ctx["packages"]:  # 逐包：旧「包名-旧版本」→ 新「包名-新版本」
        old_name = f"{package['name']}-{package['old_version']}"
        new_name = f"{package['name']}-{package['version']}"
        if old_name in new_xml:
            new_xml = new_xml.replace(old_name, new_name)
        elif new_name not in new_xml:
            raise ReleasePublishError(
                ctx["_step"], f"现行形态段不含包 {package['name']} 的「{old_name}」也不含"
                              f"「{new_name}」，文档与仓库不一致，需人工核对")
    new_xml, replaced = re.subn(re.escape(prefix) + DATE_PATTERN + re.escape("）"),
                                prefix + ctx["date"] + "）", new_xml, count=1)
    if replaced != 1:
        raise ReleasePublishError("B5 现行形态段", f"段内找不到「{prefix}YYYY-MM-DD）」形态")
    if new_xml == current_xml:
        return _status(ctx, False, "包名与日期均已最新")
    confirm = lambda snapshot: feishu.unique_paragraph(snapshot[1], snapshot[2], prefix)[1] == new_xml
    return _plan_or_run(ctx, feishu.xml_text(current_xml), feishu.xml_text(new_xml),
                        lambda: _replace_block_confirmed(ctx, paragraph.get("id"), new_xml, confirm))


# ===========六、B6 附件区多包===========
def _b6_attachments_multi(ctx: dict) -> str:
    """B6 附件区（多包）：逐包把新 zip 卡片插到该包旧版卡片之后（每个插入前重读重取锚点）。

    按 packages 顺序处理：同名卡片已存在→跳过；否则找该包旧版 zip 名卡片（必须唯一）
    为锚点插入；dry_run 只打印逐包判断。

    Args:
        ctx: 同步上下文。
    Returns:
        状态字符串。
    Raises:
        ReleasePublishError: 锚点缺失或写入后不符时抛出。
    """
    wrote = False  # 是否发生过（或将发生）写入
    for package in ctx["packages"]:
        if not ctx["dry_run"]:
            #   正式模式：每个包处理前都重读文档（插入会改变块序，锚点必须重取）；
            #   dry_run 无写入，用上下文现有快照判断即可
            ctx["install"] = feishu.read_doc(ctx["install_url"])
        if feishu.figure_by_name(ctx["install"][2], package["new_zip"]):
            print(f"[B6 附件区] {'已做过将跳过' if ctx['dry_run'] else '已做过，跳过'}（{package['new_zip']}）")
            continue
        old_figure = feishu.figure_by_name(ctx["install"][2], package["old_zip"])
        if old_figure is None:
            raise ReleasePublishError(
                ctx["_step"], f"找不到包 {package['name']} 上一版本「{package['old_zip']}」的附件卡片，"
                              f"文档与仓库不一致，需人工核对")
        package_file = ctx["package_files"][package["name"]]  # 该包新 zip 本地文件
        if ctx["dry_run"]:
            print(f"[B6 附件区] 将写入（{package['new_zip']}）")
            wrote = True
            continue
        snapshot = feishu.insert_attachment_card(ctx["install_url"], old_figure.get("id"), package_file)
        ctx["install"] = snapshot
        new_figure = feishu.figure_by_name(snapshot[2], package["new_zip"])  # 写后重读确认
        if new_figure is None or feishu.attachment_size(new_figure) != package_file.stat().st_size:
            raise ReleasePublishError(ctx["_step"],
                                      f"包 {package['name']} 的新附件卡片缺失或字节数与本地文件不一致")
        print(f"[B6 附件区] 写入完成（{package['new_zip']}）")
        wrote = True
    if not wrote:
        return _status(ctx, False, "全部包卡片已存在")
    return _status(ctx, True)
