r"""同事技能改动回流测试：插件市场目录 zip 比对/采纳全链 + 负路径（假源仓夹具，不碰真实仓）。

主要 Input：临时假源仓（三仓名目录 + git init/commit，可 checkout 还原）与构造的
「插件目录 zip」（同事 my-experts\plugins\ 同构形态：插件目录 + .codebuddy-plugin 清单，
含共享技能主本形态与顶层忽略项）。T1（真实收集）注册为 SKIP：旧 collect_skill_changes.py
的 manifest+payload 专用回流包格式已退役（用户裁决 2026-12-01），apply 只认插件目录 zip；
用例函数与注释保留，待业务仓归鸿纯技能收口后随新收集端恢复。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====同事技能改动回流测试通过/失败====定界
+ 断言计数）；退出码全过 0、任一 FAIL 1。T3 采纳写入只落在临时假源仓（git 仓内断言
diff/status 后 checkout 还原），全程不碰真实三仓。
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

# APPLY：被测 apply 脚本路径（子进程运行对象）；APPLY_MODULE：importlib 按文件路径加载的
# 模块对象（T7 定位/主本判定单测直接调用其函数）
APPLY = REPO_ROOT / "tools" / "release" / "apply_skill_changes.py"
_spec_apply = importlib.util.spec_from_file_location("release_apply_skill_changes", APPLY)
APPLY_MODULE = importlib.util.module_from_spec(_spec_apply)
_spec_apply.loader.exec_module(APPLY_MODULE)

# HUB_REPO_NAME / FORGE_REPO_NAME / ONTOLOGY_REPO_NAME：假源仓仓名（必须与 apply 的
# SOURCE_REPOS 一致才进定位域）
HUB_REPO_NAME = "aquilair-business-hub"
FORGE_REPO_NAME = "aquilair-skill-forge"
ONTOLOGY_REPO_NAME = "aquilair-ontology-forge"
# 夹具插件与技能名（自造名，非真实业务名）：forge-plugin 走①目录名精确匹配；zip 目录名
# fnb-expert 在源仓无同名目录（源目录名 fnb-expert-src），走②清单 name 匹配；shared-skill
# 为共享技能主本插件（目录名==技能名），fnb-expert-src 内为其同步副本
FORGE_PLUGIN, FNB_ZIP_NAME, FNB_SRC_DIR = "forge-plugin", "fnb-expert", "fnb-expert-src"
SHARED_SKILL, MASTER_PLUGIN = "shared-skill", "shared-skill"
# FORGE_SKILL_TEXT 等：夹具源文件内容（自造内容，非真实业务文案）
FORGE_SKILL_TEXT = "# forge-skill\n\nforge 插件自带技能基线内容。\n"
FNB_SKILL_TEXT = "# fnb-analysis\n\n专家包自带技能基线内容。\n"
GHOST_SKILL_TEXT = "# ghost-skill\n\n专家包内无主本的普通技能基线内容。\n"
SHARED_TEXT = "# shared-skill\n\n共享技能基线内容（主本与各专家包副本同步）。\n"
AGENT_TEXT = "# agent\n\n专家 agent 定义基线内容。\n"
# T3_MARKER_*：模拟同事改动注入的标记文本（diff 断言用）
T3_MARKER_FNB = "T3 同事改动：自有技能"
T3_MARKER_SHARED = "T3 同事改动：共享技能副本"


def _run(script: Path, *args: str, cwd: Path) -> tuple:
    """以子进程运行被测脚本，返回 (退出码, 合并输出)。

    Args:
        script: 被测脚本路径。
        *args: 附加命令行参数。
        cwd: 子进程工作目录。
    Returns:
        (退出码, stdout+stderr 合并文本)。
    """
    # PYTHONIOENCODING：强制子进程 stdio 用 utf-8；其余继承父进程环境
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, str(script), *args], cwd=str(cwd),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=300)
    return result.returncode, result.stdout + "\n" + result.stderr


def _git(repo: Path, *args: str) -> str:
    """在指定仓库执行 git 子命令并返回标准输出（只读查询 + T3 还原用 checkout）。

    Args:
        repo: 目标仓库路径。
        *args: git 子命令及其参数（check 失败抛 AssertionError）。
    Returns:
        去除首尾空白的标准输出。
    """
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise AssertionError("git %s 失败：%s" % (" ".join(args), (result.stderr or "").strip()))
    return result.stdout.strip()


def _report_text(path: Path) -> str:
    """读 apply 产出的报告全文（utf-8）。

    Args:
        path: 报告路径。
    Returns:
        报告文本。
    """
    return path.read_text(encoding="utf-8")


# ===========夹具构造==========
def _plugin_json(name: str, version: str) -> str:
    """构造插件清单 JSON 文本（name+version 两字段）。

    Args:
        name: 插件清单 name 字段值。
        version: 插件清单 version 字段值。
    Returns:
        JSON 文本。
    """
    return json.dumps({"name": name, "version": version}, ensure_ascii=False, indent=2) + "\n"


def _write(root: Path, rel: str, text: str) -> None:
    """在指定根下写一个 utf-8 文件（父目录自动创建）。

    Args:
        root: 目标根目录。
        rel: 相对路径（正斜杠）。
        text: 文件文本内容。
    """
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))  # 用 write_bytes 保持 LF：write_text 在 Windows 会把 \n 翻译成 \r\n


def _baseline_entries() -> dict:
    """构造与夹具源仓逐字节一致的市场 zip 条目表（含共享副本与顶层忽略项）。

    Returns:
        {zip 条目名: 文本内容}——forge-plugin 3 文件 + fnb-expert 6 文件（与源仓
        fnb-expert-src 完全一致，共享副本与主本一致）+ 1 散文件 + 1 无清单目录。
    """
    return {
        "%s/.zcode-plugin/plugin.json" % FORGE_PLUGIN: _plugin_json(FORGE_PLUGIN, "0.1.0"),
        "%s/.codebuddy-plugin/plugin.json" % FORGE_PLUGIN: _plugin_json(FORGE_PLUGIN, "0.1.0"),
        "%s/skills/forge-skill/SKILL.md" % FORGE_PLUGIN: FORGE_SKILL_TEXT,
        "%s/.zcode-plugin/plugin.json" % FNB_ZIP_NAME: _plugin_json(FNB_ZIP_NAME, "1.0.0"),
        "%s/.codebuddy-plugin/plugin.json" % FNB_ZIP_NAME: _plugin_json(FNB_ZIP_NAME, "1.0.0"),
        "%s/skills/fnb-analysis/SKILL.md" % FNB_ZIP_NAME: FNB_SKILL_TEXT,
        "%s/skills/ghost-skill/SKILL.md" % FNB_ZIP_NAME: GHOST_SKILL_TEXT,
        "%s/skills/%s/SKILL.md" % (FNB_ZIP_NAME, SHARED_SKILL): SHARED_TEXT,
        "%s/agents/agent.md" % FNB_ZIP_NAME: AGENT_TEXT,
        "notes.txt": "顶层散文件（应被忽略并在报告注明）\n",
        "stray-dir/readme.txt": "无清单目录（应被忽略并在报告注明）\n",
    }


def _build_zip(path: Path, entries: dict, wrap: str = "") -> None:
    """把条目表写成 zip（wrap 非空时整体包一层目录，模拟另一种压缩习惯）。

    Args:
        path: 输出 zip 路径。
        entries: {条目名: 文本内容}。
        wrap: 外层目录名（空串表示平铺在 zip 根）。
    """
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, text in entries.items():
            zout.writestr(("%s/%s" % (wrap, name)) if wrap else name, text.encode("utf-8"))


def _setup_fixture(base: Path) -> dict:
    """构造假源仓（两仓名目录 + git init/commit）与基准数据。

    Args:
        base: 会话级临时目录。
    Returns:
        夹具上下文 dict：base/repos（源仓库根）、forge/hub（两仓路径）、baseline（基准条目表）。
    """
    repos = base / "repos"
    forge, hub = repos / FORGE_REPO_NAME, repos / HUB_REPO_NAME
    #   1. forge 仓插件（zip 目录名精确匹配①路径；清单 name 与目录名相同）
    _write(forge, "plugins/%s/.zcode-plugin/plugin.json" % FORGE_PLUGIN, _plugin_json(FORGE_PLUGIN, "0.1.0"))
    _write(forge, "plugins/%s/.codebuddy-plugin/plugin.json" % FORGE_PLUGIN, _plugin_json(FORGE_PLUGIN, "0.1.0"))
    _write(forge, "plugins/%s/skills/forge-skill/SKILL.md" % FORGE_PLUGIN, FORGE_SKILL_TEXT)
    #   2. hub 仓专家包插件（源目录名 fnb-expert-src != zip 目录名 fnb-expert，走②清单 name 匹配；
    #      skills/shared-skill/ 为共享技能副本）
    _write(hub, "plugins/%s/.zcode-plugin/plugin.json" % FNB_SRC_DIR, _plugin_json(FNB_ZIP_NAME, "1.0.0"))
    _write(hub, "plugins/%s/.codebuddy-plugin/plugin.json" % FNB_SRC_DIR, _plugin_json(FNB_ZIP_NAME, "1.0.0"))
    _write(hub, "plugins/%s/skills/fnb-analysis/SKILL.md" % FNB_SRC_DIR, FNB_SKILL_TEXT)
    _write(hub, "plugins/%s/skills/ghost-skill/SKILL.md" % FNB_SRC_DIR, GHOST_SKILL_TEXT)
    _write(hub, "plugins/%s/skills/%s/SKILL.md" % (FNB_SRC_DIR, SHARED_SKILL), SHARED_TEXT)
    _write(hub, "plugins/%s/agents/agent.md" % FNB_SRC_DIR, AGENT_TEXT)
    #   3. hub 仓共享技能主本插件（目录名==技能名 shared-skill）
    _write(hub, "plugins/%s/.zcode-plugin/plugin.json" % MASTER_PLUGIN, _plugin_json(MASTER_PLUGIN, "1.0.0"))
    _write(hub, "plugins/%s/.codebuddy-plugin/plugin.json" % MASTER_PLUGIN, _plugin_json(MASTER_PLUGIN, "1.0.0"))
    _write(hub, "plugins/%s/skills/%s/SKILL.md" % (MASTER_PLUGIN, SHARED_SKILL), SHARED_TEXT)
    #   4. 两仓 git init + 全量提交（供采纳后 git diff/status 断言与 checkout 还原）
    for repo in (forge, hub):
        _git(repo, "init")
        _git(repo, "config", "core.autocrlf", "false")  # 关闭行尾转换：checkout 还原须与 zip 的 LF 逐字节一致
        _git(repo, "add", "-A")
        _git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.com", "commit", "-m", "init")
    return {"base": base, "repos": repos, "forge": forge, "hub": hub, "baseline": _baseline_entries()}


# ===========T1 真实收集（SKIP 保留）==========
def case_t1(check, ctx: dict) -> None:
    """T1 真实收集结构断言（SKIP 保留，不执行）：旧专用回流包格式已退役。

    用户裁决（2026-12-01）：同事直接回传本机插件市场目录的普通 zip，apply 不再消费
    collect_skill_changes.py 产出的 manifest+payload 回流包。本用例骨架保留，待业务仓
    归鸿纯技能收口后，按新收集端更新 COLLECT 路径与断言后恢复注册。

    Args:
        check: 断言登记回调。
        ctx: 会话上下文。
    """
    #   恢复前置：COLLECT 指向 hub 仓 aquilair-reflow 技能自带收集脚本（归鸿纯技能收口后按
    #   新收集端更新）；AQUILAIR_EXPERTS 为其专家清单（importlib 按文件路径加载，不依赖本仓）
    collect_path = Path(r"D:\documents\elitesland-workspace\aquilair-business-hub"
                        r"\plugins\aquilair-reflow\skills\aquilair-reflow\scripts"
                        r"\collect_skill_changes.py")
    spec = importlib.util.spec_from_file_location("hub_collect_skill_changes", collect_path)
    hub_collect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hub_collect)
    aquilair_experts = hub_collect.AQUILAIR_EXPERTS
    tmp = ctx["base"] / "t1"  # --out 指定的输出目录（zip 落这里）
    tmp.mkdir(parents=True, exist_ok=True)
    code, out = _run(collect_path, "--out", str(tmp), cwd=ctx["base"])
    check("collect 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-500:]))
    with zipfile.ZipFile(list(tmp.glob("skill-changes-*.zip"))[0]) as zf:
        names = zf.namelist()
        mani = json.loads(zf.read("manifest.json"))
    check("manifest 顶层键集为 collected_at+experts", set(mani) == {"collected_at", "experts"}, str(sorted(mani)))
    check("experts 键集 == Aquilair 清单（非 Aquilair 专家不混入）",
          set(mani["experts"]) == set(aquilair_experts), str(sorted(mani["experts"])))
    check("无目录条目与反斜杠条目", not any(n.endswith("/") or "\\" in n for n in names), "")
    payload_names = {n for n in names if n != "manifest.json"}
    expected = {"payload/%s/skills/%s" % (name, rel)
                for name, entry in mani["experts"].items() for rel in entry["files"]}
    check("payload 条目集 == manifest 文件集（双向一致）", payload_names == expected,
          "payload %d 条 vs manifest %d 条" % (len(payload_names), len(expected)))
    with zipfile.ZipFile(list(tmp.glob("skill-changes-*.zip"))[0]) as zf:  # 全量指纹复核
        bad = [n for n in sorted(payload_names)
               if hashlib.sha256(zf.read(n)).hexdigest()
               != mani["experts"][n.split("/")[1]]["files"]["/".join(n.split("/")[3:])]]
    check("全量指纹复核一致", not bad, "不符条目 %s" % bad[:3])
    check("zip 命名形如 skill-changes-YYYYMMDD-HHMMSS.zip",
          bool(re.fullmatch(r"skill-changes-\d{8}-\d{6}\.zip",
                            list(tmp.glob("skill-changes-*.zip"))[0].name)), "")


# ===========T2 全一致 dry-run 与剥层==========
def case_t2(check, ctx: dict) -> None:
    """T2 市场目录 zip dry-run 全一致：报告四态齐全、忽略项注明、版本参考、剥层习惯可用。"""
    base = ctx["base"]
    zip_path = base / "t2" / "market.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    _build_zip(zip_path, ctx["baseline"])
    report = base / "t2-report.md"
    code, out = _run(APPLY, "--zip", str(zip_path), "--repos-root", str(ctx["repos"]),
                     "--report", str(report), "--dry-run", cwd=base)
    check("apply --dry-run 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-500:]))
    text = _report_text(report)
    check("报告含两个插件节", text.count("## 插件 ") == 2, "插件节=%d" % text.count("## 插件 "))
    check("报告恰好 9 个「一致」行", text.count("[一致]") == 9, "计数=%d" % text.count("[一致]"))
    check("无同事修改/新增/缺失行", text.count("[同事修改]") == 0 and text.count("[同事新增]") == 0
          and text.count("[同事侧缺失]") == 0, "")
    check("无版本号 ⚠️ 标记", "⚠️" not in text, "")
    check("无共享技能副本标注（全一致无改动不标注）",
          "- skills/%s/：共享技能副本" % SHARED_SKILL not in text, "")
    check("忽略节含顶层散文件与无清单目录", "notes.txt" in text and "stray-dir/" in text, "")
    check("zip 清单 version 参考（同事所装版本，仅供参考）",
          "同事所装版本 v0.1.0" in text and "同事所装版本 v1.0.0" in text, "")
    #   整体包一层目录的压缩习惯：同样内容包一层 bundle/ 重测，应剥层后等价识别
    wrapped = base / "t2-wrapped.zip"
    _build_zip(wrapped, ctx["baseline"], wrap="bundle")
    code2, out2 = _run(APPLY, "--zip", str(wrapped), "--repos-root", str(ctx["repos"]),
                       "--report", str(base / "t2-report-wrapped.md"), "--dry-run", cwd=base)
    text2 = _report_text(base / "t2-report-wrapped.md")
    check("剥层 zip dry-run 退出码为 0", code2 == 0, "退出码=%d\n%s" % (code2, out2[-300:]))
    check("剥层后一致计数相同且注明已剥外层", text2.count("[一致]") == 9 and "已剥外层目录" in text2, "")


# ===========T3 模拟同事改动：比对->采纳->还原==========
def _mutated_entries(entries: dict) -> dict:
    """构造同事改动条目表：自有技能与共享副本各加一行注释，插件清单版本号 1.0.0 -> 1.1.0。

    Args:
        entries: 基准条目表。
    Returns:
        改动后的条目表（fnb-expert 三处修改）。
    """
    out = dict(entries)
    out["%s/skills/fnb-analysis/SKILL.md" % FNB_ZIP_NAME] = \
        entries["%s/skills/fnb-analysis/SKILL.md" % FNB_ZIP_NAME] + "\n<!-- %s -->\n" % T3_MARKER_FNB
    out["%s/skills/%s/SKILL.md" % (FNB_ZIP_NAME, SHARED_SKILL)] = \
        entries["%s/skills/%s/SKILL.md" % (FNB_ZIP_NAME, SHARED_SKILL)] + "\n<!-- %s -->\n" % T3_MARKER_SHARED
    out["%s/.codebuddy-plugin/plugin.json" % FNB_ZIP_NAME] = _plugin_json(FNB_ZIP_NAME, "1.1.0")
    return out


def case_t3(check, ctx: dict) -> None:
    """T3 模拟同事改动全链：dry-run 四态与标注 -> 定向采纳（含共享副本落主本）-> 还原 -> 全量采纳 -> 还原。"""
    base, hub = ctx["base"], ctx["hub"]
    tmp = base / "t3"
    tmp.mkdir(parents=True, exist_ok=True)
    mutated = tmp / "market-mutated.zip"
    _build_zip(mutated, _mutated_entries(ctx["baseline"]))
    report = tmp / "t3-report.md"
    code, out = _run(APPLY, "--zip", str(mutated), "--repos-root", str(ctx["repos"]),
                     "--report", str(report), "--dry-run", cwd=base)
    check("模拟改动 zip dry-run 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-400:]))
    text = _report_text(report)
    check("报告恰好 3 个「同事修改」", text.count("[同事修改]") == 3, "计数=%d" % text.count("[同事修改]"))
    check("报告恰好 6 个「一致」", text.count("[一致]") == 6, "计数=%d" % text.count("[一致]"))
    check("diff 含自有技能与共享副本标记行", T3_MARKER_FNB in text and T3_MARKER_SHARED in text, "")
    check("共享技能副本标注恰 1 次且指明主本", text.count("共享技能副本：改动将落主本") == 1
          and "plugins/%s/skills/%s" % (MASTER_PLUGIN, SHARED_SKILL) in text.replace("\\", "/"), "")
    check("版本号 ⚠️ 标记恰 1 次", text.count("⚠️ 含版本号字段改动") == 1, "计数=%d" % text.count("⚠️ 含版本号字段改动"))
    check("zip 清单 version 参考为改动后 1.1.0", "同事所装版本 v1.1.0" in text, "")
    #   1. 定向采纳两条（自有技能 + 共享副本），共享副本应写入主本插件目录
    code2, out2 = _run(APPLY, "--zip", str(mutated), "--repos-root", str(ctx["repos"]),
                       "--report", str(report),
                       "--adopt", "%s:skills/fnb-analysis/SKILL.md" % FNB_ZIP_NAME,
                       "--adopt", "%s:skills/%s/SKILL.md" % (FNB_ZIP_NAME, SHARED_SKILL), cwd=base)
    check("定向采纳退出码为 0", code2 == 0, "退出码=%d\n%s" % (code2, out2[-400:]))
    out2s = out2.replace("\\", "/")
    check("采纳输出恰好 2 个 ====写入==== 行", out2.count("====写入====") == 2, "计数=%d" % out2.count("====写入===="))
    check("共享副本写入目标为主本插件目录", "plugins/%s/skills/%s/SKILL.md" % (MASTER_PLUGIN, SHARED_SKILL) in out2s, "")
    check("自有技能写入目标为源仓插件目录", "plugins/%s/skills/fnb-analysis/SKILL.md" % FNB_SRC_DIR in out2s, "")
    check("采纳输出含门禁建议", "====建议门禁====" in out2 and "lint_skills" in out2, "")
    status = _git(hub, "status", "--short")
    expect = ["M", "plugins/%s/skills/fnb-analysis/SKILL.md" % FNB_SRC_DIR,
              "M", "plugins/%s/skills/%s/SKILL.md" % (MASTER_PLUGIN, SHARED_SKILL)]
    check("git status 恰好两处 M（副本落主本）", status.split() == expect, repr(status))
    stat = _git(hub, "diff", "--stat")
    check("git diff --stat 恰两文件变更", "2 files changed" in stat and FNB_SRC_DIR in stat, stat)
    _git(hub, "checkout", "--", "plugins/%s/skills/fnb-analysis/SKILL.md" % FNB_SRC_DIR,
         "plugins/%s/skills/%s/SKILL.md" % (MASTER_PLUGIN, SHARED_SKILL))
    check("checkout 还原后 hub 仓干净", _git(hub, "status", "--short") == "", repr(_git(hub, "status", "--short")))
    #   2. 全量采纳（源仓已还原，重新比对仍 3 处修改）：plugin.json 版本号改动一并写入
    code3, out3 = _run(APPLY, "--zip", str(mutated), "--repos-root", str(ctx["repos"]),
                       "--report", str(report), "--adopt-all-modified", cwd=base)
    check("--adopt-all-modified 退出码为 0", code3 == 0, "退出码=%d\n%s" % (code3, out3[-400:]))
    check("全量采纳恰好写入 3 个文件", out3.count("====写入====") == 3, "计数=%d" % out3.count("====写入===="))
    status3 = _git(hub, "status", "--short").split()
    check("全量采纳后 git status 恰三处 M", len(status3) == 6 and status3.count("M") == 3, repr(_git(hub, "status", "--short")))
    check("版本号改动写入 plugin.json", "plugins/%s/.codebuddy-plugin/plugin.json" % FNB_SRC_DIR in out3.replace("\\", "/"), "")
    _git(hub, "checkout", "--", ".")
    check("checkout 还原后 hub 仓干净", _git(hub, "status", "--short") == "", repr(_git(hub, "status", "--short")))


# ===========T4~T6 负路径==========
def case_t4(check, ctx: dict) -> None:
    """T4 负路径：zip 无任何插件目录时中文报错指名（提示压缩 my-experts\\plugins\\ 下插件目录）。"""
    base = ctx["base"]
    bad = base / "t4" / "no-plugin.zip"
    bad.parent.mkdir(parents=True, exist_ok=True)
    _build_zip(bad, {"notes.txt": "散文件\n", "stray-dir/x.txt": "无清单目录\n"})
    code, out = _run(APPLY, "--zip", str(bad), "--repos-root", str(ctx["repos"]),
                     "--report", str(base / "t4-r.md"), cwd=base)
    check("退出码为 1", code == 1, "退出码=%d\n%s" % (code, out[-300:]))
    check("报错指名并提示应压缩 my-experts\\plugins\\ 下的插件目录",
          "没有任何插件目录" in out and "my-experts" in out, out[-200:])


def case_t5(check, ctx: dict) -> None:
    """T5 负路径：zip 插件无法定位（目录名与清单 name 都命中不了）时报错并写无法定位节。"""
    base = ctx["base"]
    bad = base / "t5" / "ghost-plugin.zip"
    bad.parent.mkdir(parents=True, exist_ok=True)
    _build_zip(bad, {"ghost-plugin/.codebuddy-plugin/plugin.json": _plugin_json("ghost-plugin", "9.9.9"),
                     "ghost-plugin/skills/ghost/SKILL.md": "# ghost\n"})
    report = base / "t5-r.md"
    code, out = _run(APPLY, "--zip", str(bad), "--repos-root", str(ctx["repos"]),
                     "--report", str(report), cwd=base)
    check("退出码为 1", code == 1, "退出码=%d\n%s" % (code, out[-300:]))
    check("输出含「无法定位」", "无法定位" in out, out[-200:])
    check("报告无法定位节含 ghost-plugin", "ghost-plugin" in _report_text(report), "")


def case_t6(check, ctx: dict) -> None:
    """T6 负路径：采纳目标缺失三例——插件名无效 / 路径不在比对集 / 引用不可采纳的态。"""
    base = ctx["base"]
    tmp = base / "t6"
    tmp.mkdir(parents=True, exist_ok=True)
    zip_path = tmp / "market.zip"
    _build_zip(zip_path, ctx["baseline"])
    #   1. 插件名无效
    code1, out1 = _run(APPLY, "--zip", str(zip_path), "--repos-root", str(ctx["repos"]),
                       "--report", str(tmp / "r1.md"), "--adopt", "nosuch-plugin:skills/x/SKILL.md", cwd=base)
    check("未知插件名退出码为 1 且指名格式", code1 == 1 and "插件名有效" in out1, "退出码=%d\n%s" % (code1, out1[-200:]))
    #   2. 路径不在比对集
    code2, out2 = _run(APPLY, "--zip", str(zip_path), "--repos-root", str(ctx["repos"]),
                       "--report", str(tmp / "r2.md"),
                       "--adopt", "%s:skills/not-exist.md" % FNB_ZIP_NAME, cwd=base)
    check("路径不在比对集退出码为 1 且指名", code2 == 1 and "路径不在比对集" in out2, "退出码=%d\n%s" % (code2, out2[-200:]))
    #   3. 引用「一致」态（源仓与 zip 相同，无可采纳改动）
    code3, out3 = _run(APPLY, "--zip", str(zip_path), "--repos-root", str(ctx["repos"]),
                       "--report", str(tmp / "r3.md"),
                       "--adopt", "%s:skills/fnb-analysis/SKILL.md" % FNB_ZIP_NAME, cwd=base)
    check("一致态不可采纳退出码为 1 且指名状态", code3 == 1 and "不可采纳" in out3 and "状态=一致" in out3,
          "退出码=%d\n%s" % (code3, out3[-200:]))


# ===========T7 定位与共享主本重定向单测==========
def case_t7(check, ctx: dict) -> None:
    """T7 插件定位两步单测 + 共享技能主本重定向反例（无主本/自身即主本均不重定向）。"""
    repos = ctx["repos"]
    #   1. 步骤①：目录名精确匹配
    hits1 = APPLY_MODULE.locate_plugin(FORGE_PLUGIN, repos)
    check("①目录名精确匹配唯一命中", len(hits1) == 1 and hits1[0].name == FORGE_PLUGIN, str(hits1))
    #   2. 步骤②：清单 name 匹配（zip 目录名 fnb-expert -> 源目录名 fnb-expert-src）
    hits2 = APPLY_MODULE.locate_plugin(FNB_ZIP_NAME, repos)
    check("②清单 name 匹配唯一命中源目录名", len(hits2) == 1 and hits2[0].name == FNB_SRC_DIR, str(hits2))
    #   3. 零命中
    check("未知插件零命中返回空列表", APPLY_MODULE.locate_plugin("ghost-plugin", repos) == [], "")
    #   4. 主本判定：目录名==技能名唯一命中；普通技能名（无同名插件）不命中
    masters = APPLY_MODULE.find_master_dirs(SHARED_SKILL, repos)
    check("主本判定唯一命中 plugins/shared-skill", len(masters) == 1 and masters[0].name == MASTER_PLUGIN, str(masters))
    check("普通技能名无主本命中", APPLY_MODULE.find_master_dirs("fnb-analysis", repos) == [], "")
    #   5. 多处命中（独立小夹具：两仓各有一个清单 name=twin 的插件）
    with tempfile.TemporaryDirectory(prefix="reflow-t7b-") as tmp2:
        root2 = Path(tmp2)
        _write(root2, "%s/plugins/twin-a/.zcode-plugin/plugin.json" % HUB_REPO_NAME, _plugin_json("twin", "1.0.0"))
        _write(root2, "%s/plugins/twin-b/.zcode-plugin/plugin.json" % ONTOLOGY_REPO_NAME, _plugin_json("twin", "1.0.0"))
        hits3 = APPLY_MODULE.locate_plugin("twin", root2)
        check("清单 name 匹配两仓命中返回两目录", len(hits3) == 2, str(hits3))
    #   6. 重定向反例（行为级）：无主本的 ghost-skill 改动 + 主本插件自身的 skills 改动
    #      均不应出现共享标注（前者落专家包，后者落自身）；同时正向覆盖「同事新增」与
    #      「同事侧缺失」两态（zip 多一个新文件、少 agents/agent.md）
    tmp = ctx["base"] / "t7"
    tmp.mkdir(parents=True, exist_ok=True)
    entries = dict(ctx["baseline"])
    del entries["%s/agents/agent.md" % FNB_ZIP_NAME]  # 同事侧缺失：源仓有、zip 无
    entries["%s/docs/notes.md" % FNB_ZIP_NAME] = "# notes\n\n同事新增的普通文档。\n"  # 同事新增：zip 有、源仓无
    entries["%s/skills/ghost-skill/SKILL.md" % FNB_ZIP_NAME] = GHOST_SKILL_TEXT + "\n<!-- T7 反例：无主本 -->\n"
    entries["%s/.zcode-plugin/plugin.json" % MASTER_PLUGIN] = _plugin_json(MASTER_PLUGIN, "1.0.0")
    entries["%s/.codebuddy-plugin/plugin.json" % MASTER_PLUGIN] = _plugin_json(MASTER_PLUGIN, "1.0.0")
    entries["%s/skills/%s/SKILL.md" % (MASTER_PLUGIN, SHARED_SKILL)] = SHARED_TEXT + "\n<!-- T7 反例：自身即主本 -->\n"
    neg_zip = tmp / "redirect-negative.zip"
    _build_zip(neg_zip, entries)
    code, out = _run(APPLY, "--zip", str(neg_zip), "--repos-root", str(repos),
                     "--report", str(tmp / "t7-r.md"), "--dry-run", cwd=ctx["base"])
    text = _report_text(tmp / "t7-r.md")
    check("反例 zip dry-run 退出码为 0", code == 0, "退出码=%d\n%s" % (code, out[-300:]))
    check("反例恰好 2 个「同事修改」", text.count("[同事修改]") == 2, "计数=%d" % text.count("[同事修改]"))
    check("同事新增恰 1 处（zip 有源仓无）", text.count("[同事新增]") == 1, "计数=%d" % text.count("[同事新增]"))
    check("同事侧缺失恰 1 处（源仓有 zip 无）", text.count("[同事侧缺失]") == 1, "计数=%d" % text.count("[同事侧缺失]"))
    check("反例无共享技能副本标注", "共享技能副本：改动将落主本" not in text, "")
    check("无主本技能改动按常规落在专家包目录", "skills/ghost-skill/SKILL.md" in text, "")


# ===========报告与入口==========
def main() -> int:
    """依次执行全部用例并输出中文报告（T1 注册为 SKIP）。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # (标签, 用例函数, 是否 SKIP)；T1 待业务仓归鸿纯技能收口后恢复
    cases = [("T1 真实收集结构断言", case_t1, True),
             ("T2 市场目录 zip dry-run 全一致与剥层", case_t2, False),
             ("T3 模拟同事改动比对与采纳还原", case_t3, False),
             ("T4 负路径：zip 无任何插件目录", case_t4, False),
             ("T5 负路径：zip 插件无法定位", case_t5, False),
             ("T6 负路径：采纳目标缺失", case_t6, False),
             ("T7 插件定位与共享主本重定向正反例", case_t7, False)]
    failed, n_total, n_fail = False, 0, 0
    with tempfile.TemporaryDirectory(prefix="reflow-apply-") as base:
        ctx = _setup_fixture(Path(base))  # session 级假源仓与基准数据（全程存活）
        for label, case_fn, skip in cases:
            print("\n[%s]" % label)
            if skip:
                print("  SKIP: 待业务仓归鸿纯技能收口后恢复（旧 manifest+payload 回流包格式已退役，apply 只认插件目录 zip）")
                continue
            checks: list = []

            def check(name, ok, detail=""):
                checks.append((name, ok, detail))

            try:
                case_fn(check, ctx)
            except Exception as exc:  # 用例内任何异常都构成该断言组的失败证据，不掩盖
                check("用例执行无异常", False, "%s: %s" % (type(exc).__name__, exc))
            for name, ok, detail in checks:
                n_total += 1
                n_fail += 0 if ok else 1
                failed = failed or not ok
                print("  %s: %s (%s)" % (name, "PASS" if ok else "FAIL", detail))
        #   收尾断言：测试后假源仓还原干净（测试不留痕）
        print("\n[收尾：测试后假源仓还原检查]")
        for repo in (ctx["forge"], ctx["hub"]):
            after = _git(repo, "status", "--short")
            ok = after == ""
            n_total += 1
            n_fail += 0 if ok else 1
            failed = failed or not ok
            print("  %s git 工作区干净: %s (%s)" % (repo.name, "PASS" if ok else "FAIL", repr(after)))
    print()
    print("断言合计 %d 项，失败 %d 项" % (n_total, n_fail))
    if failed:
        print("====同事技能改动回流测试失败====")
        return 1
    print("====同事技能改动回流测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
