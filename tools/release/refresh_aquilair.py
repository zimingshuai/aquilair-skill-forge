"""Aquilair 插件 → WorkBuddy 一键刷新（供 git hook / 手动 / 定时调用）。

为什么需要它
────────────
WorkBuddy 里"卡片"和"能力"来自两个不同位置，必须一起刷新才算真的更新：

  专家卡  → <configDir>/plugins/marketplaces/my-experts/plugins/<id>/
            应用内 CustomExpertRepo.getCustomExpert() 硬编码读这里，
            并用该目录下 plugin.json 的 mtime 判断卡片缓存是否失效。
  技能    → <configDir>/plugins/cache/<市场>/<插件>/<版本>/skills/
            由 installed_plugins.json 的安装登记指向。

所以仓库内容更新后，这两处都得同步，专家中心与技能列表才会都显示新版本。

它做什么（幂等）
──────────────
  1. sync_forge_runtime()                        → forge 技能运行时副本 + 安装登记
     （forge 的技能只走 aquilair-forge 这一条通道，避免同名技能在 my-experts 再装一份；
       必须排在两个安装脚本之前——install_aquilair_workbuddy.py 的校验要求这条安装登记已存在）
  2. install_aquilair_workbuddy.py --no-backup   → aquilair-ontology-forge、aquilair-skill-forge 的卡片副本 + aquilair-ontology-forge 技能登记
  3. install_aquilair_team.py --no-backup        → 四个业务域独立专家的卡片副本 + 技能登记
  4. 汇总结果写日志 ~/.workbuddy/logs/aquilair-refresh.log

位置与配置
──────────
  真本在技能工厂仓 tools/release/（随仓库受 git 管理；发版链技能 aquilair-release 的 scripts/
  即指向该目录的联接），三个仓库的 pre-push 钩子直接调用本目录下的脚本。本机配置读
  ~/.workbuddy/aquilair-tools/config.ini（[local] 节：workspace 工作区根目录、workbuddy_user_id
  WorkBuddy 用户 id；样例见 workbuddy-refresh.example.ini）——文件缺失或字段不全直接拒绝执行。
  安装前备份与装配暂存写 ~/.workbuddy/aquilair-tools/（本机运行态目录），不写仓库。

用法
────
  python refresh_aquilair.py                  # 手动刷新一次（开发中途想提前试用未发版内容时用）
  python refresh_aquilair.py --status         # 只看仓库版本 vs 卡片/技能副本版本
  python refresh_aquilair.py --install-hooks  # 装发版门控 pre-push（仅推 v 发版标签时刷新），并清理旧版 post-merge/post-checkout
  python refresh_aquilair.py --trigger X      # git hook 调用时标记来源

hook 只写在 .git/hooks 里（本地配置，不进仓库工作树），删掉文件即停用。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from workbuddy_refresh_config import REPO_NAMES, RefreshConfigError, load_refresh_config, repo_root

# ROOT：脚本所在目录（技能工厂仓 tools/release/）——定位同目录的安装脚本，也是写进钩子的刷新脚本路径
ROOT = Path(__file__).resolve().parent
HOME = Path.home()

# CONFIG：本机配置（工作区路径等，读 ~/.workbuddy/aquilair-tools/config.ini；缺失即拒绝执行）
try:
    CONFIG = load_refresh_config()
except RefreshConfigError as exc:
    raise SystemExit(f"====拒绝执行====\n{exc}") from exc

# REPOS：三个源仓库的本地根目录（键 = 目录名 = 仓库名，都在本机配置的 workspace 下）
REPOS: dict[str, Path] = {name: repo_root(CONFIG, name) for name in REPO_NAMES}

# 各插件的清单来源目录（读 <dir>/.codebuddy-plugin/plugin.json 的 version 做版本对比）
#   四个业务域独立专家包（fnb/mfg/launch/xgimi）源在 hub 仓 plugins/ 下各占一个自包含目录（2026-12-01 重组），
#   由 install_aquilair_team.py 装配；reflow-courier 专家卡同日退役（归鸿改纯技能 plugins/aquilair-reflow）
SRC_DIR: dict[str, Path] = {
    "aquilair-ontology-forge": REPOS["aquilair-ontology-forge"] / "plugins" / "aquilair-ontology-forge",
    "aquilair-skill-forge": REPOS["aquilair-skill-forge"] / "plugins" / "aquilair-skill-forge",
    "fnb-inventory-analyst": REPOS["aquilair-business-hub"] / "plugins" / "fnb-inventory-analyst",
    "mfg-transfer-planner": REPOS["aquilair-business-hub"] / "plugins" / "mfg-transfer-planner",
    "launch-poc-advisor": REPOS["aquilair-business-hub"] / "plugins" / "launch-poc-advisor",
    "xgimi-supply-demand-balancer": REPOS["aquilair-business-hub"] / "plugins" / "xgimi-supply-demand-balancer",
}

# 插件 → installed_plugins.json 里的登记键（也就是技能走哪个市场）
INSTALL_KEY: dict[str, str] = {
    "aquilair-ontology-forge": "aquilair-ontology-forge@my-experts",
    "aquilair-skill-forge": "aquilair-skill-forge@aquilair-forge",
    "fnb-inventory-analyst": "fnb-inventory-analyst@my-experts",
    "mfg-transfer-planner": "mfg-transfer-planner@my-experts",
    "launch-poc-advisor": "launch-poc-advisor@my-experts",
    "xgimi-supply-demand-balancer": "xgimi-supply-demand-balancer@my-experts",
}

PLUGINS_ROOT = HOME / ".workbuddy" / "plugins"
EXPERT_DIR = PLUGINS_ROOT / "marketplaces" / "my-experts" / "plugins"
INSTALLED_JSON = PLUGINS_ROOT / "installed_plugins.json"
CACHE_ROOT = PLUGINS_ROOT / "cache"
LOG = HOME / ".workbuddy" / "logs" / "aquilair-refresh.log"

FORGE_KEY = "aquilair-skill-forge@aquilair-forge"
FORGE_SRC = REPOS["aquilair-skill-forge"] / "plugins" / "aquilair-skill-forge"

IGNORE_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv"}

STEPS = [
    ("install_aquilair_workbuddy.py", "aquilair-ontology-forge + aquilair-skill-forge 卡片"),
    ("install_aquilair_team.py", "四个业务域独立专家（fnb/mfg/launch/xgimi）"),
]

HOOK_TEMPLATE = """#!/bin/sh
# Aquilair · 发版门控：仅推送 v* 发版标签时刷新 WorkBuddy 专家卡与技能副本
# （发版要求工作区干净，此刻装配内容即发版快照；分支 / push 锚点推送一律不刷新）
# 由 refresh_aquilair.py --install-hooks 写入；删除本文件即停用本 hook
PY="{python}"
REFRESH="{refresh}"
[ "$AQUILAIR_SKIP_HOOK" = "1" ] && exit 0   # 由 refresh_aquilair.py --pull 自行调度时跳过
{guard}
[ -f "$REFRESH" ] || exit 0
"$PY" "$REFRESH" --trigger "{trigger}" 2>&1 | sed 's/^/[aquilair] /'
exit 0
"""

# 仅保留发版门控的 pre-push（2026-11-30 用户裁决：推送常是代码管理动作而非发布意愿，
# 本机 WorkBuddy 只跟「认可的发版」走）；pull / 切分支不再自动刷新，
# 别的机器发版后想跟：跑 --pull；开发中途想提前试用：手动跑无参刷新。
HOOKS = {
    "pre-push": (
        'RELEASE_TAG=""\n'
        'while read local_ref local_sha remote_ref remote_sha; do\n'
        '  case "$local_ref" in refs/tags/v*) RELEASE_TAG="$local_ref" ;; esac\n'
        'done\n'
        '[ -n "$RELEASE_TAG" ] || exit 0   # 只认发版标签：分支 / push 锚点等推送直接跳过'
    ),
}


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_manifest(plugin_dir: Path) -> dict:
    # 只读 .codebuddy-plugin/plugin.json——全部源目录与卡片副本的清单位置已统一（2026-12-01 hub 仓重组）
    return read_json(plugin_dir / ".codebuddy-plugin" / "plugin.json", {}) or {}


def git(repo: Path, *args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def repo_head(repo: Path) -> str:
    return git(repo, "rev-parse", "--short", "HEAD") or "?"


def repo_sha(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def repo_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain", "--untracked-files=no"))


def installed_version(key: str) -> str:
    data = read_json(INSTALLED_JSON, {}) or {}
    recs = (data.get("plugins") or {}).get(key) or []
    return str(recs[0].get("version", "-")) if recs else "-"


def fingerprint(root: Path) -> str:
    """目录指纹（相对路径 + 文件大小），用于判断运行时副本是否需要重新镜像。"""
    if not root.is_dir():
        return ""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if any(part in IGNORE_DIRS for part in rel.parts):
            continue
        if p.is_file() and p.suffix != ".pyc":
            h.update(str(rel).replace("\\", "/").encode("utf-8"))
            h.update(str(p.stat().st_size).encode())
    return h.hexdigest()


def status_rows() -> list[tuple[str, str, str, str, str]]:
    """(插件, 仓库版本, 卡片副本, 技能副本, 状态)"""
    rows = []
    for name, src in SRC_DIR.items():
        src_ver = str(read_manifest(src).get("version", "-"))
        card_ver = str(read_manifest(EXPERT_DIR / name).get("version", "-"))
        skill_ver = installed_version(INSTALL_KEY[name])
        if "-" in (src_ver, card_ver, skill_ver):
            flag = "缺包"
        elif src_ver == card_ver == skill_ver:
            flag = "一致"
        else:
            flag = "落后"
        rows.append((name, src_ver, card_ver, skill_ver, flag))
    return rows


def print_status() -> int:
    print("==== 仓库 HEAD ====")
    for repo_name, repo in REPOS.items():
        dirty = "（有未提交改动）" if repo_dirty(repo) else ""
        print(f"  {repo_name:<24} {repo_head(repo)}{dirty}")
    print()
    print(f"  {'插件':<28}{'仓库':<9}{'卡片':<9}{'技能':<9}状态")
    for name, src_ver, card_ver, skill_ver, flag in status_rows():
        print(f"  {name:<28}{src_ver:<9}{card_ver:<9}{skill_ver:<9}{flag}")
    return 0


def run_step(script: str, label: str) -> tuple[int, str]:
    path = ROOT / script
    if not path.is_file():
        return 127, f"找不到脚本 {path}"
    proc = subprocess.run(
        [sys.executable, str(path), "--no-backup"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def sync_forge_runtime(dry: bool = False) -> tuple[bool, str]:
    """把 forge 插件镜像到技能运行时副本，并对齐 installed_plugins 登记。

    forge 的卡片走 my-experts 副本，技能只走 aquilair-forge 这一条通道
    （否则同名技能会在两个市场各装一份）。这里替 WorkBuddy 完成那次同步，
    使 git 更新后技能不必等应用自己刷新市场。
    """
    version = str(read_manifest(FORGE_SRC).get("version") or "")
    if not version:
        return False, "跳过：读不到 forge 插件清单"

    dest = CACHE_ROOT / "aquilair-forge" / "aquilair-skill-forge" / version
    data = read_json(INSTALLED_JSON, {}) or {}
    plugins = data.setdefault("plugins", {})
    recs = plugins.get(FORGE_KEY) or []
    rec = recs[0] if recs else {}

    needs_mirror = not dest.is_dir() or fingerprint(FORGE_SRC) != fingerprint(dest)
    needs_record = (
        not recs
        or str(rec.get("version")) != version
        or str(rec.get("installPath")) != str(dest)
    )
    if not needs_mirror and not needs_record:
        return True, f"forge 技能副本已是 v{version}，无需改动"

    if dry:
        return True, f"[dry-run] 需镜像 forge 技能副本 → v{version}"

    if needs_mirror:
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(FORGE_SRC, dest, ignore=shutil.ignore_patterns(*IGNORE_DIRS, "*.pyc"))

    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    if not recs:
        rec = {"scope": "user", "installedAt": now}
        plugins[FORGE_KEY] = [rec]
    rec["installPath"] = str(dest)
    rec["version"] = version
    sha = repo_sha(REPOS["aquilair-skill-forge"])
    if sha:
        rec["gitCommitSha"] = sha
    rec["lastUpdated"] = now
    INSTALLED_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    action = "已镜像" if needs_mirror else "登记已对齐"
    return True, f"forge 技能副本 → v{version}（{action}）"


def append_log(trigger: str, results: list[tuple[str, int, str]], extra: list[str]) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        heads = " ".join(f"{k}@{repo_head(v)}" for k, v in REPOS.items())
        lines = [f"[{stamp}] trigger={trigger} {heads}"]
        for script, code, out in results:
            lines.append(f"  {script} → exit {code}")
            tail = [ln for ln in out.strip().splitlines() if ln.strip()][-10:]
            lines.extend(f"    {ln}" for ln in tail)
        lines.extend(f"  {ln}" for ln in extra)
        with LOG.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
    except Exception as exc:
        print(f"[warn] 写日志失败: {exc}")


def pick_remote(repo: Path) -> str:
    remotes = git(repo, "remote").split()
    for cand in ("origin", "github"):
        if cand in remotes:
            return cand
    return remotes[0] if remotes else ""


def pull_repos() -> list[tuple[str, str]]:
    """三个仓库各自 git pull --ff-only。

    远端名字不假设 origin：ontology 仓库配的是 github / gitlab 两个远端，
    没有 upstream 时就显式指定 远端+分支。失败不阻断，后续按当前工作树内容刷新。
    """
    out: list[tuple[str, str]] = []
    env = dict(os.environ, AQUILAIR_SKIP_HOOK="1")  # 避免 pull 触发 hook 后本脚本再刷一遍
    for name, repo in REPOS.items():
        before = repo_head(repo)
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        upstream = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if upstream:
            args = ["pull", "--ff-only"]
            target = upstream
        else:
            remote = pick_remote(repo)
            if not remote or not branch:
                out.append((name, "跳过：没有可用远端或处于游离 HEAD"))
                continue
            args = ["pull", "--ff-only", remote, branch]
            target = f"{remote}/{branch}"
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
            )
            msg = ((proc.stdout or "") + (proc.stderr or "")).strip()
            code = proc.returncode
        except Exception as exc:
            msg, code = str(exc), 1
        after = repo_head(repo)
        if code != 0:
            state = "拉取失败（按当前工作树继续）"
            detail = msg.splitlines()[-1] if msg else ""
        elif before != after:
            state = "已更新"
            detail = ""
        else:
            state = "已是最新"
            detail = ""
        out.append((name, f"{target} · {before} → {after} · {state}" + (f" | {detail}" if detail else "")))
    return out


def install_hooks() -> int:
    python = sys.executable.replace("\\", "/")
    refresh = str(ROOT / "refresh_aquilair.py").replace("\\", "/")
    rc = 0
    for repo_name, repo in REPOS.items():
        hooks_dir = repo / ".git" / "hooks"
        if not hooks_dir.is_dir():
            print(f"  ✗ {repo_name}: 找不到 .git/hooks")
            rc = 1
            continue
        for hook_name, guard in HOOKS.items():
            content = HOOK_TEMPLATE.format(
                python=python, refresh=refresh, trigger=hook_name, guard=guard
            )
            target = hooks_dir / hook_name
            if target.exists():
                backup = target.with_suffix(target.suffix + ".bak-aquilair")
                if not backup.exists():
                    target.replace(backup)
            with target.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            try:
                os.chmod(target, 0o755)
            except Exception:
                pass
            print(f"  ✅ {repo_name}/.git/hooks/{hook_name}")
        for legacy_name in ("post-merge", "post-checkout"):   # 旧版多触发 hook：本链路装的即停用
            legacy_hook = hooks_dir / legacy_name
            if not legacy_hook.is_file():
                continue
            legacy_text = legacy_hook.read_text(encoding="utf-8", errors="replace")
            if "refresh_aquilair.py" in legacy_text:   # 只清理本链路写的，不动用户自己的 hook
                legacy_hook.unlink()
                print(f"  🧹 {repo_name}/.git/hooks/{legacy_name}（旧版自动触发已停用）")
    print("\n  hook 只写在本机 .git/hooks，不进仓库工作树；删除文件即停用。")
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description="Aquilair 插件 → WorkBuddy 刷新")
    ap.add_argument("--trigger", default="manual", help="触发来源（manual / pre-push）")
    ap.add_argument("--status", action="store_true", help="只对比版本，不刷新")
    ap.add_argument("--install-hooks", action="store_true", help="安装发版门控 pre-push hook，并清理旧版多触发 hook")
    ap.add_argument("--pull", action="store_true", help="先从各自远端 git pull --ff-only，再刷新")
    args = ap.parse_args()

    if args.status:
        return print_status()
    if args.install_hooks:
        return install_hooks()

    pulled: list[str] = []
    if args.pull:
        print("==== 从远端拉取三个仓库 ====")
        for name, line in pull_repos():
            print(f"  {name:<24} {line}")
            pulled.append(f"{name}: {line}")
        print()

    print(f"==== Aquilair 刷新（trigger={args.trigger}）====")
    for repo_name, repo in REPOS.items():
        dirty = " （有未提交改动，按工作树内容装配）" if repo_dirty(repo) else ""
        print(f"  {repo_name} @ {repo_head(repo)}{dirty}")
    print()

    # forge 技能运行时先行：它写入的安装登记是 install_aquilair_workbuddy.py 校验的前提，
    # 排在后面会让首次刷新（登记尚不存在）在第 1 步误报失败
    print("---- forge 技能运行时")
    ok, msg = sync_forge_runtime()
    print(f"   {'✅' if ok else '❌'} {msg}")

    results: list[tuple[str, int, str]] = []
    for script, label in STEPS:
        print(f"---- {label} · {script}")
        code, out = run_step(script, label)
        results.append((script, code, out))
        for ln in [x for x in out.splitlines() if "✅" in x or "❌" in x or "校验" in x][-8:]:
            print(f"   {ln}")
        print(f"   → exit {code}")

    extra = [f"forge 技能运行时: {msg}"] + pulled

    append_log(args.trigger, results, extra)
    failed = [s for s, c, _ in results if c != 0]
    print()
    if failed or not ok:
        print(f"❌ 有失败项：{', '.join(failed) or ''} {'' if ok else 'forge 技能运行时'}")
        print(f"   完整输出见 {LOG}")
        return 1
    print("✅ 刷新完成：专家卡按 plugin.json 的 mtime 自动失效缓存，技能副本已对齐。")
    print(f"   日志：{LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
