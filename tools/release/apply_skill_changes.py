r"""同事插件市场回流：解包同事回传的本机插件市场 zip，与源仓库逐文件比对并按需采纳合入。

输入=同事把他本机 %USERPROFILE%\.workbuddy\plugins\marketplaces\my-experts\plugins\ 下的
插件目录直接压缩成的普通 zip（顶层为若干插件目录，或整体包一层目录；解析见
marketplace_zip.py），旧 manifest+payload 专用回流包格式已退役。插件定位两步：
①<仓>/plugins/<zip 插件目录名>/ 目录名精确匹配；②不中再按源仓各插件清单
（plugins/*/.zcode-plugin/plugin.json）的 name 匹配（覆盖技能工厂仓 plugins/skill-forge/
目录名 != 清单 name=aquilair-skill-forge 的差异），要求唯一命中。
比对对象=源仓库当前内容（按内容认基线，不靠版本号），对每个定位到的插件做四态：
一致（跳过）/ 同事修改（双方都有、内容不同）/ 同事新增（源库无）/ 同事侧缺失
（源库有、zip 无——多为升级新增，默认不处理仅列出）。
共享技能副本重定向：zip 专家包 skills/<技能名>/ 下的改动，若源仓存在同名独立主本插件
（plugins/<技能名>/，目录名==技能名），该技能文件的比对基线与采纳目标重定向到主本
插件目录，报告该节标注需同步各包副本。

主要 Input：--zip 同事市场目录 zip（必填）；--repos-root 源仓库根（默认 D:\documents\
elitesland-workspace）；--adopt <插件名>:<插件内相对路径>（可重复）；--adopt-all-modified；
--report 报告路径；--dry-run。主要 Output：markdown 比对报告（四态 + unified diff +
同事所装版本参考 + 版本号改动标记 + 建议命令）；仅显式采纳时写源仓库文件——不执行
任何 git 写操作，commit 由人工审阅 git diff 后走 push_record。
"""

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# SCRIPT_DIR 加入导入路径：拆分模块 marketplace_zip 与本文件同目录（命令行与 importlib 两种加载方式均生效）
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from marketplace_zip import MarketplaceZip, MarketplaceZipError, is_excluded, load_marketplace_zip

# DEFAULT_REPOS_ROOT：默认源仓库根（三仓 aquilair-* 的父目录，可用 --repos-root 覆盖）
DEFAULT_REPOS_ROOT = r"D:\documents\elitesland-workspace"
# SOURCE_REPOS：定位域=三仓（zip 插件->源仓映射按目录名/清单 name 在三仓统一的 plugins/
# 布局下搜索；repos-root 下的其他目录不参与定位）
SOURCE_REPOS = ("aquilair-ontology-forge", "aquilair-skill-forge", "aquilair-business-hub")
# STATUS_*：四态标记（报告行前缀，也是采纳判定依据）
STATUS_SAME, STATUS_MODIFIED, STATUS_ADDED, STATUS_MISSING = "一致", "同事修改", "同事新增", "同事侧缺失"
# VERSION_FLAG_TOKENS：diff 改动行命中任一子串即标记版本号字段改动（JSON 清单键 "version"
# 与 YAML frontmatter 的 metadata:/version: 键）
VERSION_FLAG_TOKENS = ('"version"', "metadata:", "version:")
# VERSION_FLAG_NOTICE：版本号改动标记文案（报告行）
VERSION_FLAG_NOTICE = "⚠️ 含版本号字段改动——版本号由维护者发版时变更，建议采纳时剔除该文件或人工核对此差异"
# SHARED_COPY_NOTICE：共享技能副本报告标注（改动落主本，采纳后需同步各包副本）
SHARED_COPY_NOTICE = "共享技能副本：改动将落主本，采纳后需运行主本所在仓同步脚本更新各包副本"
# GATE_HINTS：按仓名给出的采纳后门禁建议（技能不是模型：本体仓 lint_model 不适用）
GATE_HINTS = {
    "aquilair-business-hub": "python tools/lint_skills.py；再跑该技能 evals 目录下的评估用例",
    "aquilair-skill-forge": "python tools/lint_skills.py",
    "aquilair-ontology-forge": "技能不是模型（lint_model.py 不适用）：人工审阅 SKILL 变更，可类比跑 python tests/run_infra_tests.py",
}


class ApplyError(Exception):
    """市场回流处理失败（无法定位 / 采纳引用无效）——消息为中文。"""


def git_short(repo_dir: Path) -> str:
    """取仓库当前 HEAD 短哈希（只读查询，不写任何 git 状态）。

    Args:
        repo_dir: git 仓库目录（源仓库根下的仓名目录）。
    Returns:
        短哈希；目录不是 git 仓时返回占位说明。
    """
    result = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.stdout.strip() if result.returncode == 0 else "(非 git 仓)"


# ===========定位==========
def _plugin_dirs_by_name(name: str, repos_root: Path) -> List[Path]:
    """按目录名在三仓 plugins/ 下精确匹配插件目录。

    Args:
        name: 插件目录名。
        repos_root: 源仓库根目录。
    Returns:
        命中的插件目录列表（零/一/多个）。
    """
    return [d for repo in SOURCE_REPOS
            for d in [repos_root / repo / "plugins" / name] if d.is_dir()]


def locate_plugin(zip_name: str, repos_root: Path) -> List[Path]:
    """两步定位 zip 插件对应的源仓库插件目录（唯一命中才可比对与采纳）。

    步骤①：目录名精确匹配；步骤②：零命中时按源仓各插件清单
    （plugins/*/.zcode-plugin/plugin.json）的 name 等于 zip 插件目录名匹配。

    Args:
        zip_name: zip 内插件目录名。
        repos_root: 源仓库根目录。
    Returns:
        命中的源仓插件目录列表（唯一命中为单元素；零命中为空；多处命中含全部）。
    Raises:
        ApplyError: 步骤②读源仓插件清单失败（清单损坏是环境异常，报错指名不跳过）。
    """
    #   1. 步骤①：三仓目录名精确匹配
    hits = _plugin_dirs_by_name(zip_name, repos_root)
    if hits:
        return hits
    #   2. 步骤②：逐仓读各插件清单，name == zip 插件目录名即命中（清单名即市场名）
    for repo_name in SOURCE_REPOS:
        for manifest_path in sorted((repos_root / repo_name / "plugins").glob("*/.zcode-plugin/plugin.json")):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ApplyError("源仓插件清单读取失败（%s）：%s" % (manifest_path, exc))
            if manifest.get("name") == zip_name:
                hits.append(manifest_path.parent.parent)  # .zcode-plugin/plugin.json -> 插件目录
    return hits


def find_master_dirs(skill_name: str, repos_root: Path) -> List[Path]:
    """查源仓是否存在同名独立主本插件（plugins/<技能名>/，目录名==技能名）。

    Args:
        skill_name: zip 专家包 skills/ 下的技能目录名。
        repos_root: 源仓库根目录。
    Returns:
        三仓中目录名恰为技能名的插件目录列表（唯一命中才可作重定向目标）。
    """
    return _plugin_dirs_by_name(skill_name, repos_root)


# ===========比对==========
def plugin_file_map(plugin_dir: Path) -> Dict[str, bytes]:
    """读源仓某插件目录全部比对文件（排除运行时痕迹），键为插件内相对路径。

    Args:
        plugin_dir: 源仓插件目录。
    Returns:
        {插件内相对路径: 文件内容}。
    """
    return {p.relative_to(plugin_dir).as_posix(): p.read_bytes()
            for p in sorted(plugin_dir.rglob("*"))
            if p.is_file() and not is_excluded(p.relative_to(plugin_dir).parts)}


def compare(market_zip: MarketplaceZip, repos_root: Path) -> dict:
    """全量比对：定位 zip 插件并逐文件判定四态（含共享技能副本主本重定向），产出报告数据。

    Args:
        market_zip: load_marketplace_zip 的解析结果。
        repos_root: 源仓库根目录。
    Returns:
        报告数据 {zip 插件名: {"version":…, "manifest_name":…, "hits":…, "items":[…]}}。
        无法定位的插件无 items；唯一命中插件的 items 按「写入基目录」分组（常规组 +
        各重定向组），每项含 base_dir（写入目标根目录）、entries（{插件内相对路径: 四态}）、
        targets（{插件内相对路径: 写入目标路径}）、sources（{…: 源仓基线内容或 None}）、
        shared_skill（重定向技能名，常规组为 None）、repo/head（基线所在仓名与 HEAD）。
    """
    report: dict = {}
    head_cache: Dict[str, str] = {}  # 仓名 -> 短哈希（同仓只查一次 git）
    for name in market_zip.plugin_names():
        zip_files = market_zip.plugins[name]
        info = {"version": market_zip.versions[name],
                "manifest_name": market_zip.manifest_names[name], "items": []}
        hits = locate_plugin(name, repos_root)
        info["hits"] = hits
        if len(hits) != 1:  # 零/多处命中：进报告「无法定位」节，由 main 报错退出
            report[name] = info
            continue
        plugin_dir = hits[0]
        #   1. 识别共享技能副本重定向：zip 内 skills/<X>/ 子树且三仓恰有一个目录名==X 的
        #      主本插件；X 恰为本插件定位目录（自身即主本）时不重定向
        redirects: Dict[str, Path] = {}  # 技能名 X -> 主本插件目录
        for candidate in sorted({rel.split("/")[1] for rel in zip_files
                                 if rel.startswith("skills/") and rel.count("/") >= 2}):
            masters = find_master_dirs(candidate, repos_root)
            if len(masters) == 1 and masters[0] != plugin_dir:
                redirects[candidate] = masters[0]
        #   2. 按写入基目录分组比对：常规组（落本插件目录）+ 各重定向组（落主本 skills/<X>/ 子树）
        redirect_prefixes = ["skills/%s/" % x for x in sorted(redirects)]
        groups = [("", plugin_dir)] + [(prefix, redirects[prefix[7:-1]] / "skills" / prefix[7:-1])
                                       for prefix in redirect_prefixes]
        for rel_prefix, base_dir in groups:
            # zip 侧本组子树（键=插件内相对路径）；常规组剔除全部重定向子树，防跨组重复
            if rel_prefix:
                sub = {rel: data for rel, data in zip_files.items() if rel.startswith(rel_prefix)}
            else:
                sub = {rel: data for rel, data in zip_files.items()
                       if not any(rel.startswith(p) for p in redirect_prefixes)}
            base_files = plugin_file_map(base_dir)
            item = {"base_dir": base_dir, "entries": {}, "targets": {}, "sources": {},
                    "shared_skill": None if rel_prefix == "" else rel_prefix[7:-1]}
            sub_rels = {rel[len(rel_prefix):] for rel in sub}  # 相对基目录的子树键
            for rel in sorted(sub):
                src = base_files.get(rel[len(rel_prefix):])
                item["targets"][rel] = base_dir / rel[len(rel_prefix):]
                item["sources"][rel] = src
                item["entries"][rel] = (STATUS_ADDED if src is None
                                        else STATUS_SAME if src == sub[rel] else STATUS_MODIFIED)
            for src_rel in sorted(set(base_files) - sub_rels):  # 源库有、zip 无（多为升级新增）
                # 常规组剔除属重定向子树的基线文件（键空间与 zip rel 同为插件内相对路径，
                # 直接按 skills/<X>/ 前缀匹配）：该子树已划给重定向组按主本比对，不按本插件
                # 记「同事侧缺失」（否则同键覆盖成缺失态，采纳时误判不可采纳）
                if not rel_prefix and any(src_rel.startswith(p) for p in redirect_prefixes):
                    continue
                rel = rel_prefix + src_rel
                item["targets"][rel] = base_dir / src_rel
                item["sources"][rel] = base_files[src_rel]
                item["entries"][rel] = STATUS_MISSING
            repo_dir = base_dir.relative_to(repos_root.resolve()).parts[0]
            if repo_dir not in head_cache:
                head_cache[repo_dir] = git_short(repos_root / repo_dir)
            item["repo"], item["head"] = repo_dir, head_cache[repo_dir]
            info["items"].append(item)
        report[name] = info
    return report


def unified_diff(source_bytes: Optional[bytes], peer_bytes: bytes) -> str:
    """生成同事修改/新增文件的 unified diff（context 3，方向：源仓库当前 -> 同事版本）。

    Args:
        source_bytes: 源仓库当前内容（同事新增时为 None）。
        peer_bytes: 同事回传内容。
    Returns:
        diff 文本（utf-8 解码失败处用替换字符，不掩盖行数差异）。
    """
    source_lines = (b"" if source_bytes is None else source_bytes).decode("utf-8", "replace").splitlines(keepends=True)
    peer_lines = peer_bytes.decode("utf-8", "replace").splitlines(keepends=True)
    from_label = "源仓库当前（新增前不存在）" if source_bytes is None else "源仓库当前"
    return "".join(difflib.unified_diff(source_lines, peer_lines, fromfile=from_label, tofile="同事版本", n=3))


def has_version_flag(diff_text: str) -> bool:
    """判断 diff 的改动行是否涉及版本号字段（用于报告 ⚠️ 标记）。

    Args:
        diff_text: unified diff 全文。
    Returns:
        改动行（+/- 行，排除文件头 +++/---）含 "version" / metadata: / version: 之一时为 True。
    """
    return any(line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
               and any(token in line for token in VERSION_FLAG_TOKENS)
               for line in diff_text.splitlines())


# ===========报告==========
def build_report(market_zip: MarketplaceZip, report: dict) -> str:
    """把比对结果渲染成 markdown 报告（四态逐文件行 + diff + 标注 + 忽略与无法定位 + 建议命令）。

    Args:
        market_zip: load_marketplace_zip 的解析结果（zip 路径、版本参考、忽略清单）。
        report: compare 返回的报告数据。
    Returns:
        报告全文（markdown 文本）。
    """
    lines = ["# 同事插件市场回流比对报告", "",
             "- 回流 zip：%s" % market_zip.zip_path.resolve(),
             "- 比对对象：源仓库当前内容（按内容认基线，不靠版本号）"]
    if market_zip.wrapped_dir:  # 整体包一层目录的压缩习惯：注明已剥层
        lines.append("- 已剥外层目录：%s/（整体包一层目录的压缩习惯）" % market_zip.wrapped_dir)
    if market_zip.ignored:  # 顶层散文件与无清单目录：列出并忽略
        lines.append("- 忽略的非插件内容：%s" % "、".join(market_zip.ignored))
    lines.append("")
    for name, info in report.items():
        title = "## 插件 %s（同事所装版本 v%s，仅供参考）" % (name, info["version"])
        if info["manifest_name"] != name:  # zip 清单 name 与目录名不同：注明
            title += "（清单 name=%s，与目录名不同）" % info["manifest_name"]
        lines += [title, ""]
        if len(info["hits"]) != 1:
            continue
        for item in info["items"]:
            has_change = any(status in (STATUS_MODIFIED, STATUS_ADDED)
                             for status in item["entries"].values())
            if item["shared_skill"] and has_change:  # 共享技能副本有改动：标注落主本与同步提示
                lines.append("- skills/%s/：%s（主本 %s）"
                             % (item["shared_skill"], SHARED_COPY_NOTICE, item["base_dir"].resolve()))
            for rel, status in sorted(item["entries"].items()):
                lines.append("- [%s] %s ｜ 源仓 %s@%s" % (status, rel, item["repo"], item["head"]))
            for rel, status in sorted(item["entries"].items()):
                if status not in (STATUS_MODIFIED, STATUS_ADDED):
                    continue
                diff_text = unified_diff(item["sources"].get(rel), market_zip.file_bytes(name, rel))
                if has_version_flag(diff_text):  # 版本号字段改动：该文件条目加 ⚠️ 标记行
                    lines.append("  %s" % VERSION_FLAG_NOTICE)
                lines += ["", "```diff"] + diff_text.splitlines() + ["```"]
        lines.append("")
    pending = [(name, info) for name, info in report.items() if len(info["hits"]) != 1]
    if pending:
        lines += ["## 无法定位", ""]
        for name, info in pending:
            reason = ("零命中：源仓库三仓 plugins/ 下既无同名插件目录，也无清单 name 等于 %s 的插件"
                      "（新插件？先确认它属于哪个仓）" % name) if not info["hits"] \
                else "多处命中：%s" % "、".join(str(h) for h in info["hits"])
            lines.append("- 插件 %s：%s" % (name, reason))
        lines.append("")
    lines += ["## 建议后续命令", "",
              "1. `git diff` 审阅确认改动内容；",
              "2. 采纳后按仓跑门禁（hub：`python tools/lint_skills.py` + 该技能 evals；forge："
              "`python tools/lint_skills.py`；ontology：人工审阅 SKILL 变更）；",
              "3. 共享技能副本改动落在主本：采纳后运行主本所在仓同步脚本更新各包副本；",
              "4. 审阅确认后走 push_record 提交。"]
    return "\n".join(lines) + "\n"


# ===========采纳==========
def do_adopt(market_zip: MarketplaceZip, report: dict, repos_root: Path,
             adopt_specs: List[str], adopt_all: bool) -> List[str]:
    """执行采纳：把选中的同事修改/新增文件写入源仓库（打印每次写入，绝不碰 git）。

    Args:
        market_zip: load_marketplace_zip 的解析结果。
        report: compare 返回的报告数据。
        repos_root: 源仓库根目录（门禁提示按写入目标所在仓名给出）。
        adopt_specs: --adopt 参数列表（格式 <插件名>:<插件内相对路径>）。
        adopt_all: True 表示采纳全部同事修改与同事新增。
    Returns:
        实际写入的源仓库绝对路径列表。
    Raises:
        ApplyError: 采纳引用无法解析（插件名未知 / 路径不在比对集）或引用了不可采纳的态。
    """
    wanted: List[Tuple[str, str]] = []  # 待采纳 (zip 插件名, 插件内相对路径)
    for spec in adopt_specs:
        plugin, sep, rel = spec.partition(":")
        if not sep or plugin not in report:
            raise ApplyError("--adopt 格式应为 <插件名>:<插件内相对路径> 且插件名有效：%s" % spec)
        wanted.append((plugin, rel))
    if adopt_all:
        for name, info in report.items():
            for item in info.get("items", []):
                wanted.extend((name, rel) for rel, status in item["entries"].items()
                              if status in (STATUS_MODIFIED, STATUS_ADDED))
    written: List[str] = []
    for plugin, rel in wanted:
        item = next((it for it in report[plugin].get("items", []) if rel in it["entries"]), None)
        if item is None:
            if not report[plugin].get("items"):
                raise ApplyError("不可采纳（%s / %s）：插件无法定位" % (plugin, rel))
            raise ApplyError("不可采纳（%s / %s）：路径不在比对集" % (plugin, rel))
        if item["entries"][rel] in (STATUS_MISSING, STATUS_SAME):
            raise ApplyError("不可采纳（%s / %s）：状态=%s" % (plugin, rel, item["entries"][rel]))
        target = item["targets"][rel]  # 写入目标 = 比对基目录 + 相对路径（共享副本已重定向主本）
        print("====写入====: %s" % target.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(market_zip.file_bytes(plugin, rel))
        written.append(str(target.resolve()))
    for repo_name in sorted({Path(w).relative_to(repos_root.resolve()).parts[0] for w in written}):
        print("====建议门禁====: %s" % GATE_HINTS.get(repo_name, "人工审阅该仓技能变更（%s）" % repo_name))
    return written


# ===========进程入口==========
def main() -> int:
    """入口：解包扫描 -> 定位比对 -> 写报告 -> （按需）采纳 -> 退出码汇总。

    Returns:
        进程退出码：成功 0；zip 无插件目录 / 无法定位 / 采纳引用无效为 1。
    """
    parser = argparse.ArgumentParser(description="同事插件市场回流：与源仓库比对并按需采纳（默认只出报告零写入）")
    parser.add_argument("--zip", required=True,
                        help="同事回传的本机插件市场目录 zip（my-experts\\plugins\\ 下插件目录的压缩包）")
    parser.add_argument("--repos-root", default=DEFAULT_REPOS_ROOT, help="源仓库根目录（默认 %(default)s）")
    parser.add_argument("--adopt", action="append", default=[], metavar="插件名:路径",
                        help="采纳指定文件（<插件名>:<插件内相对路径>，可重复）")
    parser.add_argument("--adopt-all-modified", action="store_true", help="采纳全部同事修改与同事新增文件")
    parser.add_argument("--report", default="skill-change-report.md", help="报告输出路径（默认 %(default)s）")
    parser.add_argument("--dry-run", action="store_true", help="只出报告，不写源仓库")
    args = parser.parse_args()
    zip_path, repos_root = Path(args.zip), Path(args.repos_root)
    try:
        if not zip_path.is_file():
            raise ApplyError("回流 zip 不存在：%s" % zip_path)
        print("====解包扫描====: %s" % zip_path)
        market_zip = load_marketplace_zip(zip_path)
        print("====定位与比对====: 源仓库根 %s，zip 插件 %d 个" % (repos_root, len(market_zip.plugins)))
        report = compare(market_zip, repos_root)
        report_path = Path(args.report)
        report_path.write_text(build_report(market_zip, report), encoding="utf-8")
        counts = [sum(1 for info in report.values() for it in info.get("items", [])
                      for st in it["entries"].values() if st == status)
                  for status in (STATUS_MODIFIED, STATUS_ADDED)]
        n_und = sum(1 for info in report.values() if len(info["hits"]) != 1)
        print("====比对完成====: 报告 %s（同事修改 %d、同事新增 %d、无法定位 %d）"
              % (report_path.resolve(), counts[0], counts[1], n_und))
        if n_und:
            raise ApplyError("存在 %d 个无法定位的插件（零命中或多处命中），详见报告" % n_und)
        if args.dry_run or not (args.adopt or args.adopt_all_modified):
            print("====零写入====: --dry-run 或未指定采纳参数，仅输出报告")
            return 0
        written = do_adopt(market_zip, report, repos_root, args.adopt, args.adopt_all_modified)
        print("====采纳完成====: 写入 %d 个文件（git diff 审阅确认后走 push_record 提交）" % len(written))
        return 0
    except (ApplyError, MarketplaceZipError) as exc:
        print("====回流失败====: %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
