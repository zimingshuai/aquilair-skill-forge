r"""用户端技能改动回流：解包同事回传 zip，与源仓库逐文件比对并按需采纳合入。

配套：同事端收集脚本 collect_skill_changes.py（唯一事实源在 hub 仓回流卡 aquilair-reflow
技能自带 scripts/）产出 skill-changes-*.zip，经飞书传回后用本脚本比对源仓库。
比对对象=源仓库当前内容（按内容认基线，不靠版本号），四态：
一致（跳过）/ 同事修改（双方都有、内容不同）/ 同事新增（源库无）/ 同事侧缺失
（源库有、payload 无——多为升级新增，默认不处理仅列出）。

主要 Input：--zip 回流包（必填）；--repos-root 源仓库根（默认 D:\documents\elitesland-workspace）；
--adopt <专家名>:<技能内相对路径>（可重复）；--adopt-all-modified；--report 报告路径；
--dry-run。主要 Output：markdown 比对报告（四态 + unified diff + 建议命令）；仅显式
采纳时写源仓库文件——不执行任何 git 写操作，commit 由人工审阅 git diff 后走 push_record。
"""

import argparse
import difflib
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# DEFAULT_REPOS_ROOT：默认源仓库根（三仓 aquilair-* 的父目录，可用 --repos-root 覆盖）
DEFAULT_REPOS_ROOT = r"D:\documents\elitesland-workspace"
# SOURCE_REPOS：定位域=规格给定的三仓（技能->仓映射不硬编码，按技能目录名在三仓统一的
# plugins/<插件>/skills 布局下搜索并消解主本；repos-root 下的其他目录不参与定位）
SOURCE_REPOS = ("aquilair-ontology-forge", "aquilair-skill-forge", "aquilair-business-hub")
# EXCLUDED_DIRS / EXCLUDED_SUFFIX：与同事端对称的排除项（收集时排除的文件不进比对域）
EXCLUDED_DIRS = {"__pycache__", ".meta-cache"}
EXCLUDED_SUFFIX = ".pyc"
# STATUS_*：四态标记（报告行前缀，也是采纳判定依据）
STATUS_SAME, STATUS_MODIFIED, STATUS_ADDED, STATUS_MISSING = "一致", "同事修改", "同事新增", "同事侧缺失"
# GATE_HINTS：按仓名给出的采纳后门禁建议（技能不是模型：本体仓 lint_model 不适用）
GATE_HINTS = {
    "aquilair-business-hub": "python tools/lint_skills.py；再跑该技能 evals 目录下的评估用例",
    "aquilair-skill-forge": "python tools/lint_skills.py",
    "aquilair-ontology-forge": "技能不是模型（lint_model.py 不适用）：人工审阅 SKILL 变更，可类比跑 python tests/run_infra_tests.py",
}


class ApplyError(Exception):
    """回流处理失败（结构异常 / 指纹不符 / 无法定位 / 采纳引用无效）——消息为中文。"""


def is_excluded(rel_parts: Tuple[str, ...]) -> bool:
    """判断相对路径是否属于排除项（与同事端 collect_skill_changes.py 同一规则）。

    Args:
        rel_parts: 相对路径各段元组。
    Returns:
        True 表示应排除（构建缓存 / 字节码 / 元缓存）。
    """
    return any(part in EXCLUDED_DIRS for part in rel_parts) or rel_parts[-1].endswith(EXCLUDED_SUFFIX)


def sha256_bytes(data: bytes) -> str:
    """计算字节串 sha256 指纹。

    Args:
        data: 文件内容字节串。
    Returns:
        十六进制 sha256 字符串。
    """
    return hashlib.sha256(data).hexdigest()


def load_payload(zip_path: Path) -> Tuple[dict, Dict[str, Dict[str, bytes]]]:
    """解包回流 zip 并完成结构与指纹校验（manifest 与 payload 必须严格一致）。

    Args:
        zip_path: 回流包路径。
    Returns:
        (manifest 字典, {专家名: {技能内相对路径: 文件内容字节串}})。
    Raises:
        ApplyError: zip 损坏、缺 manifest、payload 结构异常或指纹不符（报错指名）。
    """
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()  # 全部条目名（正斜杠）
            if "manifest.json" not in names:
                raise ApplyError("zip 缺 manifest.json，不是 collect_skill_changes.py 产出的回流包：%s" % zip_path)
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            experts = manifest.get("experts")
            if not isinstance(experts, dict) or not experts:
                raise ApplyError("manifest.json 缺 experts 字段或为空")
            payload: Dict[str, Dict[str, bytes]] = {name: {} for name in experts}
            for entry in names:  # 逐条目核对归属与重复
                if entry == "manifest.json":
                    continue
                head = entry.split("/")
                if len(head) < 4 or head[0] != "payload" or head[2] != "skills" or head[1] not in experts:
                    raise ApplyError("zip 结构异常条目（不在 payload/<专家>/skills/ 域内或专家未知）：%s" % entry)
                rel = "/".join(head[3:])
                if rel in payload[head[1]]:
                    raise ApplyError("zip 内重复条目：%s" % entry)
                payload[head[1]][rel] = zf.read(entry)
        for name, entry in experts.items():  # manifest.files 与 payload 文件集、指纹双向核对
            declared: Dict[str, str] = entry.get("files") or {}
            for rel in declared:
                if rel not in payload[name]:
                    raise ApplyError("manifest 声称的文件在 payload 缺失（%s）：%s" % (name, rel))
            for rel, data in payload[name].items():
                if rel not in declared:
                    raise ApplyError("payload 多出 manifest 未声明的文件（%s）：%s" % (name, rel))
                if sha256_bytes(data) != declared[rel]:
                    raise ApplyError("指纹不符（%s）：%s" % (name, rel))
        return manifest, payload
    except zipfile.BadZipFile as exc:
        raise ApplyError("不是合法 zip 文件（%s）：%s" % (zip_path, exc))


def locate_top(top: str, repos_root: Path) -> Tuple[List[Path], bool]:
    """在三仓统一的 plugins/<插件>/skills 布局下搜索同名技能顶层条目（目录或文件），并消解共享技能主本。

    三仓（本体/工厂/业务）技能布局一致：技能位于 <仓>/plugins/<插件>/skills/。多处命中时
    若恰有一个命中所在的插件目录名等于技能名（主本，其余命中为同步副本），定位到
    主本并标记共享；否则原样返回全部命中（由调用方按零/多处命中处理）。

    Args:
        top: payload skills/ 顶层条目名（技能目录名或顶层文件名）。
        repos_root: 源仓库根目录。
    Returns:
        (消解后的命中路径列表, 是否为共享技能主本消解)——唯一命中为单元素列表且
        共享标记 False；主本消解后为主本单元素列表且共享标记 True；零命中或无主本
        的多处命中原样返回且共享标记 False。
    """
    hits: List[Path] = []
    for repo_name in SOURCE_REPOS:  # 定位域=三仓；技能->仓映射按目录名搜索得出，不硬编码
        repo_dir = repos_root / repo_name
        # 三仓统一布局：技能在 plugins/<插件>/skills/ 下（业务仓插件目录已归入 plugins/）
        for skills_dir in sorted(repo_dir.glob("plugins/*/skills")):
            target = skills_dir / top
            if target.exists():
                hits.append(target)
    shared = False  # 是否发生了共享技能主本消解（报告层据此提示同步副本）
    if len(hits) > 1:
        masters = [p for p in hits if p.parent.parent.name == top]  # 所在插件目录名 == 技能名 → 主本
        if len(masters) == 1:
            hits, shared = masters, True  # 共享技能：定位主本，其余命中视为副本不参与比对
    return hits, shared


def list_source_files(skills_dir: Path, top: str) -> Dict[str, Path]:
    """列源仓库某技能顶层条目下全部比对文件（排除构建缓存类，键相对 skills_dir）。

    Args:
        skills_dir: 源仓库的 skills/ 目录。
        top: 技能顶层条目名（目录或文件）。
    Returns:
        {相对 skills_dir 的正斜杠路径: 绝对路径}——与 payload 键同一键空间。
    """
    target = skills_dir / top
    if target.is_file():
        return {top: target}
    return {p.relative_to(skills_dir).as_posix(): p for p in sorted(target.rglob("*"))
            if p.is_file() and not is_excluded(p.relative_to(skills_dir).parts)}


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


def compare(payload: Dict[str, Dict[str, bytes]], manifest: dict, repos_root: Path) -> dict:
    """全量比对：定位技能目录并逐文件判定四态，产出报告数据。

    Args:
        payload: load_payload 返回的 payload 映射。
        manifest: manifest 字典（取 experts 的基线信息）。
        repos_root: 源仓库根目录。
    Returns:
        报告数据 {专家: {"entry":…, "items":[{"top","hits","status","sources","skills_dir","repo","head"}]}}。
    """
    report: dict = {}
    head_cache: Dict[str, str] = {}  # 仓名 -> 短哈希（同仓只查一次 git）
    for name, files in payload.items():
        entry = manifest["experts"][name]
        info = {"entry": entry, "items": []}
        for top in sorted({rel.split("/")[0] for rel in files}):  # skills/ 顶层条目名（目录或文件）
            hits, shared = locate_top(top, repos_root)
            item = {"top": top, "hits": hits, "shared": shared, "status": {}, "sources": {}}
            if len(hits) == 1:  # 唯一命中：键空间统一为相对源 skills_dir，逐文件比对
                skills_dir = hits[0].parent
                item["skills_dir"] = skills_dir
                top_rels = {rel for rel in files if rel == top or rel.startswith(top + "/")}
                source_files = list_source_files(skills_dir, top)
                for rel in sorted(top_rels):
                    src = source_files.get(rel)
                    item["sources"][rel] = src.read_bytes() if src else None
                    if src is None:
                        item["status"][rel] = STATUS_ADDED
                    elif src.read_bytes() != files[rel]:
                        item["status"][rel] = STATUS_MODIFIED
                    else:
                        item["status"][rel] = STATUS_SAME
                for rel in sorted(set(source_files) - top_rels):  # 源库有、payload 无（多为升级新增）
                    item["status"][rel] = STATUS_MISSING
                    item["sources"][rel] = source_files[rel].read_bytes()
                repo_dir = skills_dir.relative_to(repos_root).parts[0]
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


def peer_bytes(zip_path: Path, expert: str, rel: str) -> bytes:
    """按需回读 zip 内同事文件内容（diff 渲染与采纳写入用，避免全量驻留内存）。

    Args:
        zip_path: 回流包路径。
        expert: 专家名。
        rel: 技能内相对路径。
    Returns:
        文件内容字节串（zip 内无此条目时返回空串）。
    """
    with zipfile.ZipFile(zip_path) as zf:
        target = "payload/%s/skills/%s" % (expert, rel)
        return zf.read(target) if target in zf.namelist() else b""


def build_report(zip_path: Path, report: dict) -> str:
    """把比对结果渲染成 markdown 报告（四态逐文件行 + diff + 无法定位 + 建议命令）。

    Args:
        zip_path: 回流包路径。
        report: compare 返回的报告数据。
    Returns:
        报告全文（markdown 文本）。
    """
    lines = ["# 技能改动回流比对报告", "", "- 回流包：%s" % zip_path.resolve(),
             "- 比对对象：源仓库当前内容（按内容认基线，不靠版本号）", ""]
    for name, info in report.items():
        entry = info["entry"]
        lines.append("## 专家 %s（基线 v%s，市场 %s）" % (name, entry.get("version", "?"), entry.get("market", "?")))
        lines.append("")
        for item in info["items"]:
            if len(item["hits"]) != 1:
                continue
            if item.get("shared"):  # 共享技能（主本+副本消解定位）：提示采纳后同步副本
                lines.append("- [共享技能] %s：改动落在主本，采纳后需运行主本所在仓的同步脚本更新副本"
                             % item["top"])
            for rel, status in sorted(item["status"].items()):
                lines.append("- [%s] %s ｜ 基线 %s ｜ 源仓 %s@%s"
                             % (status, rel, entry.get("version", "?"), item["repo"], item["head"]))
            for rel, status in sorted(item["status"].items()):
                if status in (STATUS_MODIFIED, STATUS_ADDED):  # 同事修改/新增附 unified diff
                    lines += ["", "```diff"] + unified_diff(item["sources"].get(rel),
                                                            peer_bytes(zip_path, name, rel)).splitlines() + ["```"]
        lines.append("")
    pending = [(name, item) for name, info in report.items() for item in info["items"] if len(item["hits"]) != 1]
    if pending:
        lines += ["## 无法定位", ""]
        for name, item in pending:
            reason = "零命中（源仓库各仓 plugins/*/skills 下均无同名条目——新技能？）" if not item["hits"] \
                else "多处命中：%s" % "、".join(str(h) for h in item["hits"])
            lines.append("- %s / %s：%s" % (name, item["top"], reason))
        lines.append("")
    lines += ["## 建议后续命令", "",
              "1. `git diff` 审阅确认改动内容；",
              "2. 采纳后按仓跑门禁（hub：`python tools/lint_skills.py` + 该技能 evals；forge："
              "`python tools/lint_skills.py`；ontology：人工审阅 SKILL 变更）；",
              "3. 审阅确认后走 push_record 提交。"]
    return "\n".join(lines) + "\n"


def do_adopt(zip_path: Path, report: dict, repos_root: Path, adopt_specs: List[str],
             adopt_all: bool) -> List[str]:
    """执行采纳：把选中的同事修改/新增文件写入源仓库（打印每次写入，绝不碰 git）。

    Args:
        zip_path: 回流包路径。
        report: compare 返回的报告数据。
        repos_root: 源仓库根目录。
        adopt_specs: --adopt 参数列表（格式 <专家名>:<技能内相对路径>）。
        adopt_all: True 表示采纳全部同事修改与同事新增。
    Returns:
        实际写入的源仓库绝对路径列表。
    Raises:
        ApplyError: 采纳引用无法解析（专家/路径未知）或引用了不可采纳的态。
    """
    wanted: List[Tuple[str, str]] = []  # 待采纳 (专家名, 技能内相对路径)
    for spec in adopt_specs:
        expert, sep, rel = spec.partition(":")
        if not sep or expert not in report:
            raise ApplyError("--adopt 格式应为 <专家名>:<技能内相对路径> 且专家名有效：%s" % spec)
        wanted.append((expert, rel))
    if adopt_all:
        for name, info in report.items():
            for item in info["items"]:
                wanted.extend((name, rel) for rel, status in item["status"].items()
                              if status in (STATUS_MODIFIED, STATUS_ADDED))
    written: List[str] = []
    for expert, rel in wanted:
        item = next((it for it in report[expert]["items"]
                     if rel in it["status"] and len(it["hits"]) == 1), None)
        if item is None or item["status"][rel] in (STATUS_MISSING, STATUS_SAME):
            state = "无法定位或源库独有" if item is None else item["status"][rel]
            raise ApplyError("不可采纳（%s / %s）：状态=%s" % (expert, rel, state))
        target = item["skills_dir"] / rel  # 写入目标 = 源 skills/ 目录 + 技能内相对路径
        print("====写入====: %s" % target.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(peer_bytes(zip_path, expert, rel))
        written.append(str(target.resolve()))
    for repo_name in sorted({Path(w).relative_to(repos_root.resolve()).parts[0] for w in written}):
        print("====建议门禁====: %s" % GATE_HINTS.get(repo_name, "人工审阅该仓技能变更（%s）" % repo_name))
    return written


def main() -> int:
    """入口：解包校验 -> 比对 -> 写报告 -> （按需）采纳 -> 退出码汇总。

    Returns:
        进程退出码：成功 0；无法定位 / 校验失败 / 采纳引用无效为 1。
    """
    parser = argparse.ArgumentParser(description="同事技能改动回流：与源仓库比对并按需采纳（默认只出报告零写入）")
    parser.add_argument("--zip", required=True, help="同事回传的 skill-changes-*.zip 路径")
    parser.add_argument("--repos-root", default=DEFAULT_REPOS_ROOT, help="源仓库根目录（默认 %(default)s）")
    parser.add_argument("--adopt", action="append", default=[], metavar="专家:路径",
                        help="采纳指定文件（<专家名>:<技能内相对路径>，可重复）")
    parser.add_argument("--adopt-all-modified", action="store_true", help="采纳全部同事修改与同事新增文件")
    parser.add_argument("--report", default="skill-change-report.md", help="报告输出路径（默认 %(default)s）")
    parser.add_argument("--dry-run", action="store_true", help="只出报告，不写源仓库")
    args = parser.parse_args()
    zip_path, repos_root = Path(args.zip), Path(args.repos_root)
    try:
        if not zip_path.is_file():
            raise ApplyError("回流包不存在：%s" % zip_path)
        print("====解包与校验====: %s" % zip_path)
        manifest, payload = load_payload(zip_path)
        print("====定位与比对====: 源仓库根 %s" % repos_root)
        report = compare(payload, manifest, repos_root)
        report_path = Path(args.report)
        report_path.write_text(build_report(zip_path, report), encoding="utf-8")
        n_mod = sum(1 for info in report.values() for it in info["items"]
                    for st in it["status"].values() if st == STATUS_MODIFIED)
        n_add = sum(1 for info in report.values() for it in info["items"]
                    for st in it["status"].values() if st == STATUS_ADDED)
        n_und = sum(1 for info in report.values() for it in info["items"] if len(it["hits"]) != 1)
        print("====比对完成====: 报告 %s（同事修改 %d、同事新增 %d、无法定位 %d）"
              % (report_path.resolve(), n_mod, n_add, n_und))
        if n_und:
            raise ApplyError("存在 %d 个无法定位的技能条目（零命中或多处命中），详见报告" % n_und)
        if args.dry_run or not (args.adopt or args.adopt_all_modified):
            print("====零写入====: --dry-run 或未指定采纳参数，仅输出报告")
            return 0
        written = do_adopt(zip_path, report, repos_root, args.adopt, args.adopt_all_modified)
        print("====采纳完成====: 写入 %d 个文件（git diff 审阅确认后走 push_record 提交）" % len(written))
        return 0
    except ApplyError as exc:
        print("====回流失败====: %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
