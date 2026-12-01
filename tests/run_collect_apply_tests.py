r"""同事技能改动回流测试：collect 收集 -> apply 比对/采纳全链 + 负路径。

主要 Input：本机真实环境——installed_plugins.json（真收集）、三仓源仓库（真比对，
只读）+ 系统临时目录（zip 重打包、报告落盘、负路径构造）。collect 收集脚本唯一
事实源在 hub 仓 aquilair-reflow 技能自带 scripts/（COLLECT 指向该文件，用 importlib
按文件路径加载，本仓 tools/release 不再有副本）。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====同事技能改动回流测试通过/失败====
定界）；退出码全过 0、任一 FAIL 1。T3 采纳会对源仓库 hub 仓产生唯一写入，用例内
git checkout 还原并把还原后状态打印进断言证据（测试不留痕）。T7 为 locate_top
定位单测（临时目录假布局，不依赖真实仓库）。
"""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# REPO_ROOT：本仓（技能工厂仓）根目录——apply 维护者侧工具仍在本仓发布链
REPO_ROOT = Path(__file__).resolve().parent.parent

# COLLECT：同事改动收集脚本唯一事实源（hub 仓 plugins/ 布局 aquilair-reflow 技能自带脚本，
# 由同事侧回流专家「归鸿」执行）；APPLY：被测 apply 脚本路径（子进程运行对象）
COLLECT = Path(r"D:\documents\elitesland-workspace\aquilair-business-hub"
               r"\plugins\reflow-courier\skills\aquilair-reflow\scripts"
               r"\collect_skill_changes.py")
APPLY = REPO_ROOT / "tools" / "release" / "apply_skill_changes.py"

# HUB_COLLECT_MODULE：importlib 按文件路径加载的收集脚本模块对象（AQUILAIR_EXPERTS
# 清单与 resolve_desktop_dir 的来源，不经过本仓导入路径）
_spec = importlib.util.spec_from_file_location("hub_collect_skill_changes", COLLECT)
HUB_COLLECT_MODULE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(HUB_COLLECT_MODULE)
# AQUILAIR_EXPERTS：Aquilair 分发专家清单（来自 hub 仓收集脚本）
AQUILAIR_EXPERTS = HUB_COLLECT_MODULE.AQUILAIR_EXPERTS
# APPLY_MODULE：importlib 按文件路径加载的 apply 脚本模块对象（locate_top 单测直接调用）
_spec_apply = importlib.util.spec_from_file_location("release_apply_skill_changes", APPLY)
APPLY_MODULE = importlib.util.module_from_spec(_spec_apply)
_spec_apply.loader.exec_module(APPLY_MODULE)
# DEFAULT_ROOT / HUB_REPO / T3_TARGET：apply 默认源仓库根、hub 仓、T3 模拟改动目标文件
DEFAULT_ROOT = Path(r"D:\documents\elitesland-workspace")
HUB_REPO = DEFAULT_ROOT / "aquilair-business-hub"
T3_EXPERT, T3_REL = "fnb-inventory-analyst", "fnb-inventory-analysis/SKILL.md"
T3_PAYLOAD_KEY = "payload/%s/skills/%s" % (T3_EXPERT, T3_REL)
T3_MARKER = "p5 回流测试注释：同事改动模拟"
T3_REPO_REL = "plugins/fnb-inventory-analyst/skills/" + T3_REL


def _run(script: Path, *args: str, cwd: Path) -> tuple:
    """以子进程运行被测脚本，返回 (退出码, 合并输出)。

    Args:
        script: 被测脚本路径。
        *args: 附加命令行参数。
        cwd: 子进程工作目录（apply 的默认报告落在 cwd；collect 的 zip 落盘由 --out 决定）。
    Returns:
        (退出码, stdout+stderr 合并文本)。
    """
    # PYTHONIOENCODING：强制子进程 stdio 用 utf-8；其余继承父进程环境（collect 依赖
    # USERPROFILE 定位安装登记，环境不全会使 Path.home() 崩溃）
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, str(script), *args], cwd=str(cwd),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=300)
    return result.returncode, result.stdout + "\n" + result.stderr


def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出（只读查询 + T3 还原用 checkout）。

    Args:
        repo: 目标仓库路径。
        *args: git 子命令及其参数。
        check: 为 False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError("git %s 失败：%s" % (" ".join(args), (result.stderr or "").strip()))
    return result.stdout.strip()


def _repack(src_zip: Path, dst_zip: Path, mutate) -> None:
    """按原结构重打 zip：读全部条目 -> mutate 原地修改 -> 写新 zip。

    Args:
        src_zip: 源 zip。
        dst_zip: 重打后的 zip。
        mutate: 回调，入参 {条目名: 内容字节串}，可原地修改。
    """
    with zipfile.ZipFile(src_zip) as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}
    mutate(entries)
    with zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)


def _report_text(path: Path) -> str:
    """读 apply 产出的报告全文（utf-8）。

    Args:
        path: 报告路径。
    Returns:
        报告文本。
    """
    return path.read_text(encoding="utf-8")


# ===========一、真实收集与全链比对（T1~T2）==========
def case_t1(check, ctx: dict) -> None:
    """T1 真实收集结构断言：--out 定向落盘/桌面解析/zip 命名/manifest 键集/文件集一致/全量指纹。"""
    tmp = ctx["base"] / "t1"  # --out 指定的输出目录（zip 落这里，供 T2/T3 复用）
    tmp.mkdir(parents=True, exist_ok=True)
    #   cwd 设为 session 基目录（区别于 --out 目录）：证明 zip 由 --out 决定而非落 cwd
    code, out = _run(COLLECT, "--out", str(tmp), cwd=ctx["base"])
    check("collect 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-500:]))
    desktop = HUB_COLLECT_MODULE.resolve_desktop_dir()  # 只解析桌面位置，不往桌面写任何文件
    check("resolve_desktop_dir 返回的桌面目录存在", desktop.is_dir(), str(desktop))
    zips = list(tmp.glob("skill-changes-*.zip"))
    check("zip 落在 --out 目录且命名形如 skill-changes-YYYYMMDD-HHMMSS.zip", len(zips) == 1 and
          bool(re.fullmatch(r"skill-changes-\d{8}-\d{6}\.zip", zips[0].name)),
          "找到 %s" % [p.name for p in zips])
    zp = zips[0]
    ctx["zip"] = str(zp)  # 供 T2/T3/T5 复用（session 目录全程存活）
    with zipfile.ZipFile(zp) as zf:
        names = zf.namelist()
        mani = json.loads(zf.read("manifest.json"))
    check("manifest 顶层键集为 collected_at+experts", set(mani) == {"collected_at", "experts"}, str(sorted(mani)))
    check("experts 键集 == Aquilair 清单（非 Aquilair 专家不混入）",
          set(mani["experts"]) == set(AQUILAIR_EXPERTS), str(sorted(mani["experts"])))
    check("无目录条目与反斜杠条目", not any(n.endswith("/") or "\\" in n for n in names), "")
    payload_names = {n for n in names if n != "manifest.json"}
    expected = {"payload/%s/skills/%s" % (name, rel)
                for name, entry in mani["experts"].items() for rel in entry["files"]}
    check("payload 条目集 == manifest 文件集（双向一致）", payload_names == expected,
          "payload %d 条 vs manifest %d 条" % (len(payload_names), len(expected)))
    with zipfile.ZipFile(zp) as zf:  # 全量指纹复核（不止抽查）
        bad = [n for n in sorted(payload_names)
               if hashlib.sha256(zf.read(n)).hexdigest()
               != mani["experts"][n.split("/")[1]]["files"]["/".join(n.split("/")[3:])]]
    check("全量指纹复核一致", not bad, "不符条目 %s" % bad[:3])


def case_t2(check, ctx: dict) -> None:
    """T2 真实全链 dry-run：本机内容=源仓库当前，报告应全「一致」。"""
    report = ctx["base"] / "t2-report.md"
    code, out = _run(APPLY, "--zip", ctx["zip"], "--report", str(report), "--dry-run", cwd=ctx["base"])
    check("apply --dry-run 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-500:]))
    text = _report_text(report)
    check("报告含至少 1 个专家节", text.count("## 专家 ") >= 1, "专家节=%d" % text.count("## 专家 "))
    check("报告无「同事修改」", text.count("[同事修改]") == 0, "计数=%d" % text.count("[同事修改]"))
    check("报告含「一致」行", text.count("[一致]") >= 1, "计数=%d" % text.count("[一致]"))


# ===========二、模拟同事改动：比对->采纳->还原（T3）==========
def _mutate_t3(entries: dict) -> None:
    """T3 改动回包：目标 SKILL.md 尾部加一行注释，并同步 manifest 指纹（先改后收的同款形态）。"""
    data = entries[T3_PAYLOAD_KEY] + ("\n<!-- %s -->\n" % T3_MARKER).encode("utf-8")
    entries[T3_PAYLOAD_KEY] = data
    mani = json.loads(entries["manifest.json"])
    mani["experts"][T3_EXPERT]["files"][T3_REL] = hashlib.sha256(data).hexdigest()
    entries["manifest.json"] = json.dumps(mani, ensure_ascii=False, indent=2).encode("utf-8")


def case_t3(check, ctx: dict) -> None:
    """T3 模拟同事改动全链：dry-run 恰一个同事修改 -> 采纳 -> diff 断言 -> checkout 还原。"""
    tmp = ctx["base"] / "t3"
    tmp.mkdir(parents=True, exist_ok=True)
    check("hub 仓工作区干净（前置自检，不干净即 FAIL）", _git(HUB_REPO, "status", "--short") == "",
          _git(HUB_REPO, "status", "--short"))
    mutated = tmp / "skill-changes-mutated.zip"
    _repack(Path(ctx["zip"]), mutated, _mutate_t3)
    report = tmp / "t3-report.md"
    code, out = _run(APPLY, "--zip", str(mutated), "--report", str(report), "--dry-run", cwd=tmp)
    check("模拟包 dry-run 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-400:]))
    text = _report_text(report)
    check("报告恰好一个「同事修改」", text.count("[同事修改]") == 1, "计数=%d" % text.count("[同事修改]"))
    check("diff 含模拟注释行", T3_MARKER in text, "")
    code2, out2 = _run(APPLY, "--zip", str(mutated), "--report", str(report),
                       "--adopt", "%s:%s" % (T3_EXPERT, T3_REL), cwd=tmp)
    check("采纳退出码为 0", code2 == 0, "退出码=%d\n%s" % (code2, out2[-400:]))
    check("采纳输出含 ====写入==== 与目标路径", "====写入====" in out2
          and T3_REPO_REL in out2.replace("\\", "/"), out2[-300:])
    stat = _git(HUB_REPO, "diff", "--stat")
    lines = stat.splitlines()
    check("git diff --stat 恰好该文件一处变更", len(lines) == 2 and T3_REPO_REL in lines[0]
          and "1 file changed" in lines[1], stat)
    status = _git(HUB_REPO, "status", "--short")
    #   _git 已 strip 前导空格，按词匹配状态与路径（XY 状态列 + 文件路径恰好两组词）
    check("git status 恰好该文件 M", status.split() == ["M", T3_REPO_REL], repr(status))
    _git(HUB_REPO, "checkout", "--", T3_REPO_REL)  # 测试还原：checkout 撤销采纳写入
    after = _git(HUB_REPO, "status", "--short")
    check("checkout 还原后 hub 仓工作区干净（测试不留痕）", after == "", repr(after))


# ===========三、负路径（T4~T6）==========
def case_t4(check, ctx: dict) -> None:
    """T4 负路径：zip 缺 manifest.json 时报错退出。"""
    with tempfile.TemporaryDirectory(prefix="p5-t4-") as tmp:
        bad = Path(tmp) / "no-manifest.zip"
        with zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as zout:
            zout.writestr("payload/demo/demo.txt", "x")
        code, out = _run(APPLY, "--zip", str(bad), "--report", str(Path(tmp) / "r.md"), cwd=Path(tmp))
        check("退出码为 1", code == 1, "退出码=%d\n%s" % (code, out[-300:]))
        check("输出含「缺 manifest.json」", "缺 manifest.json" in out, out[-200:])


def case_t5(check, ctx: dict) -> None:
    """T5 负路径：payload 内容被篡改而 manifest 未同步时指纹不符报错退出（报错指名）。"""
    with tempfile.TemporaryDirectory(prefix="p5-t5-") as tmp:
        bad = Path(tmp) / "tampered.zip"

        def mutate(entries: dict) -> None:
            key = "payload/xgimi-supply-demand-balancer/skills/jimi-sdb/SKILL.md"
            entries[key] = entries[key] + b"tampered\n"  # 只改 payload 不动 manifest -> 指纹不符

        _repack(Path(ctx["zip"]), bad, mutate)
        code, out = _run(APPLY, "--zip", str(bad), "--report", str(Path(tmp) / "r.md"), cwd=Path(tmp))
        check("退出码为 1", code == 1, "退出码=%d\n%s" % (code, out[-300:]))
        check("输出含「指纹不符」并指名文件", "指纹不符" in out and "jimi-sdb/SKILL.md" in out, out[-200:])


def case_t6(check, ctx: dict) -> None:
    """T6 负路径：未知技能名（源仓库无同名技能目录）时「无法定位」报错退出。"""
    with tempfile.TemporaryDirectory(prefix="p5-t6-") as tmp:
        bad = Path(tmp) / "ghost.zip"
        rel, data = "ghost-skill/README.md", b"ghost\n"
        mani = {"collected_at": "2026-01-01T00:00:00", "experts": {T3_EXPERT: {
            "market": "my-experts", "version": "0.0.0-test", "install_path": "test",
            "files": {rel: hashlib.sha256(data).hexdigest()}}}}
        with zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as zout:
            zout.writestr("manifest.json", json.dumps(mani, ensure_ascii=False, indent=2))
            zout.writestr("payload/%s/skills/%s" % (T3_EXPERT, rel), data)
        code, out = _run(APPLY, "--zip", str(bad), "--report", str(Path(tmp) / "r.md"), cwd=Path(tmp))
        check("退出码为 1", code == 1, "退出码=%d\n%s" % (code, out[-300:]))
        check("输出含「无法定位」", "无法定位" in out, out[-200:])
        check("报告无法定位节含 ghost-skill", "ghost-skill" in _report_text(Path(tmp) / "r.md"), "")


# ===========四、locate_top 定位单测（临时目录假布局，不依赖真实仓库）==========
def case_t7(check, ctx: dict) -> None:
    """T7 locate_top 定位单测：主本+两副本定位到主本；两处命中无主本原样多处命中。"""
    with tempfile.TemporaryDirectory(prefix="p5-t7-") as tmp:
        root = Path(tmp)  # 假源仓库根（目录名取 SOURCE_REPOS 里的仓名才进定位域）
        forge = root / "aquilair-skill-forge"  # 假工厂仓：plugins/<插件>/skills
        hub = root / "aquilair-business-hub"  # 假业务仓：plugins/<插件>/skills（三仓统一布局）
        #   1. 主本 + 两副本：共享技能 aquilair-data-delivery 的真实形态——主本插件目录名
        #      与技能名相同（aquilair-data-delivery 包），fnb 与 mfg 两个专家包内为同步副本
        (hub / "plugins" / "aquilair-data-delivery" / "skills" / "aquilair-data-delivery").mkdir(parents=True)
        (hub / "plugins" / "fnb-inventory-analyst" / "skills" / "aquilair-data-delivery").mkdir(parents=True)
        (hub / "plugins" / "mfg-transfer-planner" / "skills" / "aquilair-data-delivery").mkdir(parents=True)
        hits, shared = APPLY_MODULE.locate_top("aquilair-data-delivery", root)
        check("主本+两副本定位到主本且共享标记为真",
              len(hits) == 1 and hits[0].parent.parent.name == "aquilair-data-delivery" and shared,
              str(hits))
        #   2. 两处命中但无主本：两个所在插件目录名都不等于技能名，原样返回多处
        (forge / "plugins" / "alpha-pack" / "skills" / "twin-skill").mkdir(parents=True)
        (hub / "plugins" / "beta-pack" / "skills" / "twin-skill").mkdir(parents=True)
        hits2, shared2 = APPLY_MODULE.locate_top("twin-skill", root)
        check("两处命中无主本原样返回多处（不消解）",
              len(hits2) == 2 and not shared2, str(hits2))


# ===========五、报告与入口==========
def main() -> int:
    """依次执行全部用例并输出中文报告。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    cases = [("T1 真实收集结构断言", case_t1), ("T2 真实全链 dry-run 全一致", case_t2),
             ("T3 模拟同事改动比对与采纳还原", case_t3), ("T4 负路径：zip 缺 manifest", case_t4),
             ("T5 负路径：指纹不符", case_t5), ("T6 负路径：未知技能名", case_t6),
             ("T7 locate_top 主本定位与多处命中", case_t7)]
    failed, ctx = False, {}
    with tempfile.TemporaryDirectory(prefix="p5-collect-apply-") as base:
        ctx["base"] = Path(base)  # session 级临时目录：T1 收集的 zip 与 T2/T3 产物全程存活
        for label, case_fn in cases:
            print("\n[%s]" % label)
            checks: list = []

            def check(name, ok, detail=""):
                checks.append((name, ok, detail))

            try:
                case_fn(check, ctx)
            except Exception as exc:  # 用例内任何异常都构成该断言组的失败证据，不掩盖
                check("用例执行无异常", False, "%s: %s" % (type(exc).__name__, exc))
            for name, ok, detail in checks:
                print("  %s: %s (%s)" % (name, "PASS" if ok else "FAIL", detail))
                failed = failed or not ok
    print()
    if failed:
        print("====同事技能改动回流测试失败====")
        return 1
    print("====同事技能改动回流测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
