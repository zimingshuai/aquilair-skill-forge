"""hub 多包线「新包接入零手工」端到端轮：v0.8.0 后新增第五包目录，配置一字不改发 v0.9.0。

主要 Input：hub 夹具工作仓库（主 e2e 已发 v0.8.0）、命令行参数（两份验收靶副本地址、
通知群）、tools/release/release_record.py（真实发版链）。第五包 = zenith-demand-scout v0.1.0
（合法清单 + 复用技能实体 + displayName/profession），字母序排 order 之外最后。
主要 Output：控制台打印发版完整输出与逐项断言（发现自动纳入 / 组合版本 / B1 目录
清单段 / B4 括号清单 / B5 包段 / B6 分组末卡兜底 / profile 新人设 / 旧四包零打扰）。
"""

import json
import sys
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径以复用飞书原语
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

import release_publish_feishu as feishu
from release_publish_e2e_testkit import _commit_file, _run_tool, check
from release_publish_e2e_hub_cases import COMPOSITE_NEW, EXPERTS_TEXT_V080, HUB_PACKAGES

# FIFTH_PACKAGE / FIFTH_VERSION：第五包名与版本（字母序排 order 四包之外、追加在最后）
FIFTH_PACKAGE = "zenith-demand-scout"
FIFTH_VERSION = "0.1.0"
# FIFTH_DISPLAY / FIFTH_PROFESSION：第五包人设（displayName.zh / profession.zh）
FIFTH_DISPLAY = "岳清岚"
FIFTH_PROFESSION = "全域供应链哨兵"
# NEW_FIGURE / NOTE_V090：第五包安装包名与 v0.9.0 版本节正文
NEW_FIGURE = f"{FIFTH_PACKAGE}-{FIFTH_VERSION}.zip"
NOTE_V090 = f"- 新包接入 e2e：新增第五专家包 {FIFTH_PACKAGE} v{FIFTH_VERSION}（其余四包版本不变）"
# FIVE_NAMES / COMPOSITE_V090：五包有效顺序与 v0.9.0 组合版本（zenith 未列 order，字母序追加最后）
FIVE_NAMES = [name for name, _, _, _ in HUB_PACKAGES] + [FIFTH_PACKAGE]
COMPOSITE_V090 = "v1.3.1（fnb）＋ v1.3.0（mfg / launch）＋ v1.1.0（xgimi）＋ v0.1.0（zenith）"


def add_fifth_package_and_release(repo: Path, args) -> None:
    """新增第五包目录（配置文件一字不改）并发版 v0.9.0，逐项断言发现自动纳入与文档再生成。

    Args:
        repo: hub 夹具工作仓库路径（v0.8.0 已发）。
        args: 命令行参数（文档地址、通知群、label）。
    """
    from datetime import date
    today = date.today().isoformat()  # 发版日期（release_record 取当天）
    #   1. 第五包（plugins/ 下，与既有包同布局）：合法清单（含 displayName/profession）
    #      + 人设文件；技能复用已有实体
    _commit_file(repo, f"plugins/{FIFTH_PACKAGE}/.codebuddy-plugin/plugin.json", json.dumps({
        "name": FIFTH_PACKAGE, "version": FIFTH_VERSION, "expertType": "agent",
        "agentName": FIFTH_PACKAGE, "avatar": "avatars/expert.jpg",
        "agents": [f"./agents/{FIFTH_PACKAGE}.md"], "skills": ["./skills/skill-data-delivery"],
        "displayName": {"en": "Yue", "zh": FIFTH_DISPLAY},
        "profession": {"en": "Supply Chain Scout", "zh": FIFTH_PROFESSION}},
        ensure_ascii=False), "chore: 第五包清单")
    _commit_file(repo, f"plugins/{FIFTH_PACKAGE}/agents/{FIFTH_PACKAGE}.md",
                 f"# {FIFTH_PACKAGE} 人设\n", "chore: 第五包人设")
    #   2. 配置文件一字不改，直接走真实发版链（预检→建节→打标签→推远程→飞书发布）
    release_record = REPO_ROOT / "tools" / "release" / "release_record.py"  # 发版脚本路径
    code, out = _run_tool(repo, release_record, "--version", "v0.9.0", "--note", NOTE_V090)
    print("====新包接入轮发版命令完整输出====")
    print(out)
    check("新包轮发版退出码为 0", code == 0, f"退出码={code}")
    #   3. 日志断言：发现自动纳入（列出五包）、组合版本含新包且排最后、五包 zip 定位
    check("新包轮发现日志列出五包", "====发现包目录====" in out
          and all(name in out.split("====发现包目录====", 1)[1].split("====")[0] for name in FIVE_NAMES),
          out[:600])
    check("新包轮组合版本含新包且排最后", COMPOSITE_V090 in out, "")
    five_zips = [f"{name}-{ver}.zip" for name, _, ver, _ in HUB_PACKAGES] + [NEW_FIGURE]  # 五包 zip 名
    check("新包轮定位安装包含五个 zip", "====定位安装包====" in out
          and all(zip_name in out for zip_name in five_zips), out[-500:])
    check("新包轮旧组合版本对照出现", COMPOSITE_NEW in out, "")
    #   4. 旧四包全部跳过零打扰：B6 四包「已做过，跳过」+ zenith 兜底锚点插入
    check("新包轮 B6 旧四包卡片全部跳过", all(
        f"[B6 附件区] 已做过，跳过（{zip_name}）" in out for zip_name in five_zips[:4]), out[-700:])
    check("新包轮 B6 新包走分组末卡兜底", "新包 zenith-demand-scout 无旧版卡片，改用分组末卡兜底锚点" in out
          and f"[B6 附件区] 写入完成（{NEW_FIGURE}）" in out, out[-500:])
    check("新包轮 B1 目录清单段重写", "[B1 清单表·目录清单段] 完成" in out, "")
    check("新包轮 B4 括号清单重写", "[B4 安装步骤·括号清单] 完成" in out, "")
    check("新包轮 B1 版本格重写为五包组合", f"替换后: {COMPOSITE_V090}" in out, "")
    assert_new_package_docs(args, today)


def assert_new_package_docs(args, today: str) -> None:
    """对两份验收靶副本做新包接入轮的内容断言（文档五处更新与旧内容零打扰）。

    Args:
        args: 命令行参数（文档地址）。today: 发版日期。
    """
    #   1. 版本记录副本：v0.9.0 条目与七个附件（源码快照 / 五包 zip / diffstat）
    _, _, changelog_tree = feishu.read_doc(args.changelog_doc)
    blocks = feishu.top_blocks(changelog_tree)
    entry = feishu.find_unique_prefixed(blocks, "业务应用包 v0.9.0（", expect_tag="h3")
    check("新包轮 A1 条目标题写入", feishu.visible_text(entry).strip() == f"业务应用包 v0.9.0（{today}）", "")
    h2 = feishu.find_unique_heading(changelog_tree, "h2", "业务应用包记录：")
    section = feishu.section_range(blocks, blocks.index(h2), {"h1", "h2", "hr"})
    figures = feishu.figures_in(section)
    expected = {f"{args.hub_label}-v0.9.0-src.zip", f"{args.hub_label}-v0.9.0-diffstat.txt",
                *[f"{name}-{ver}.zip" for name, _, ver, _ in HUB_PACKAGES], NEW_FIGURE}
    check("新包轮 A2 七个附件卡片齐全", expected <= figures, f"缺={sorted(expected - figures)}")
    #   2. 主文档副本：目录清单段五包、括号清单、现行形态段、内容格人设、B6 分组末卡
    _, _, install_tree = feishu.read_doc(args.install_doc)
    install_cells = feishu.table_row_cells(install_tree, "安装包", "fnb-inventory-analyst")
    package_text = feishu.visible_text(install_cells[0]).strip()
    five_listing = " / ".join(FIVE_NAMES)  # 五包有效顺序连接
    check("新包轮 B1 目录清单段从四包变五包", five_listing in package_text
          and "zenith-demand-scout" in package_text, package_text[:140])
    check("新包轮 B1 版本格为五包组合版本", feishu.visible_text(install_cells[1]).strip() == COMPOSITE_V090,
          feishu.visible_text(install_cells[1]).strip())
    content_text = feishu.visible_text(install_cells[2]).strip()
    check("新包轮 profile 含新包人设", f"{FIFTH_DISPLAY}·{FIFTH_PROFESSION}" in content_text
          and content_text.startswith("一域一独立专家："), content_text[:140])
    bracket_hits = [li for li in install_tree.iter("li") if "zenith-demand-scout" in feishu.visible_text(li)]
    check("新包轮 B4 括号清单含新包且唯一", len(bracket_hits) == 1
          and " / ".join(FIVE_NAMES) in feishu.visible_text(bracket_hits[0]), "")
    state_hits = [p for p in install_tree.iter("p")
                  if feishu.visible_text(p).strip().startswith("现行形态（")]
    state_text = feishu.visible_text(feishu.unique_in(state_hits, "现行形态段")).strip()
    check("新包轮 B5 包段追加新包名-版本", "zenith-demand-scout-0.1.0" in state_text
          and f"现行形态（{today}）" in state_text, state_text[:160])
    check("新包轮 B6 新包卡片存在", feishu.figure_by_name(install_tree, NEW_FIGURE) is not None, "")
    #   3. B6 位置断言：新包卡在「业务应用包：」分组内、位于 xgimi 旧卡之后（分组末卡兜底）
    h3 = feishu.find_unique_heading(install_tree, "h3", "业务应用包：")
    top = feishu.top_blocks(install_tree)
    group = feishu.section_range(top, top.index(h3), {"h1", "h2", "h3", "hr"})
    group_figure_names = [fig.find("source").get("name") for block in group
                          for fig in block.iter("figure") if fig.find("source") is not None]
    check("新包轮 B6 新包卡为分组最后一张", group_figure_names and group_figure_names[-1] == NEW_FIGURE,
          f"分组卡序={group_figure_names}")
    #   旧四包各自的现行卡（v0.8.0 后的最新版本卡）仍在分组内——零打扰
    current_cards = [f"{name}-{ver}.zip" for name, _, ver, _ in HUB_PACKAGES]
    check("新包轮 B6 旧四包现行卡片仍全在（零打扰）",
          all(card in group_figure_names for card in current_cards), f"分组卡序={group_figure_names}")
