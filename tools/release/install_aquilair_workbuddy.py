"""把 Aquilair 两个单专家插件安装/更新到本机 WorkBuddy（只动宿主侧，不改三个仓库）。

设计口径：
  1. 只更新宿主侧安装态，三个仓库的文件一个不改；
  2. aquilair-business-hub 走专家团形态，由姊妹脚本 install_aquilair_team.py 负责，
     本脚本只处理 aquilair-ontology-forge（ontology）与 aquilair-skill-forge（forge）两个单专家包；
  3. 专家卡一律放 my-experts 本地市场的副本目录；技能通道按包而定（见 SPECS 的 skill_channel）：
     ontology 登记在 my-experts，forge 只走 aquilair-forge 目录市场（随仓库由 WorkBuddy 自动同步，
     refresh_aquilair.py 的 sync_forge_runtime 也会代为镜像），本脚本不登记 aquilair-skill-forge@my-experts，
     避免同名技能两处加载。

每个插件做三件事（全部幂等）：
  A. 装配包 → ~/.workbuddy/plugins/marketplaces/my-experts/plugins/<name>/   （专家中心扫描源）
  B. 同一份包 → ~/.workbuddy/plugins/cache/my-experts/<name>/<version>/        （技能运行时副本）
  C. 登记 my-experts/.codebuddy-plugin/marketplace.json + 用户 experts.json + installed_plugins.json

退役（不删文件，只摘登记）：
  - aquilair-supply-chain-advisor（单顾问包，被专家团包取代；技能集重叠避免两处加载）

用法：
  python install_aquilair_workbuddy.py --dry-run   # 只打印计划
  python install_aquilair_workbuddy.py             # 执行（先备份三份配置）
  python install_aquilair_workbuddy.py --check     # 只校验安装态是否已达标

位置与配置
──────────
  真本在技能工厂仓 tools/release/（随仓库受 git 管理）；本机配置读 ~/.workbuddy/aquilair-tools/config.ini
  （[local] 节：workspace 工作区根目录、workbuddy_user_id WorkBuddy 用户 id；样例见
  workbuddy-refresh.example.ini）——文件缺失或字段不全直接拒绝执行。安装前备份（backup/）与
  装配暂存（.stage/）写 ~/.workbuddy/aquilair-tools/（本机运行态目录），不写仓库。

注意：改完需重启 WorkBuddy，专家卡与技能列表才刷新。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from workbuddy_refresh_config import RefreshConfigError, RUNTIME_DIR, experts_json, load_refresh_config, repo_root

# ===========一、路径与插件规格===========
# CONFIG：本机配置（工作区路径、WorkBuddy 用户 id，读 ~/.workbuddy/aquilair-tools/config.ini；缺失即拒绝执行）
try:
    CONFIG = load_refresh_config()
except RefreshConfigError as exc:
    raise SystemExit(f"====拒绝执行====\n{exc}") from exc

WB = Path.home() / ".workbuddy"
MY_EXPERTS = WB / "plugins" / "marketplaces" / "my-experts"
MARKETPLACE_JSON = MY_EXPERTS / ".codebuddy-plugin" / "marketplace.json"
EXPERTS_JSON = experts_json(CONFIG)
INSTALLED_JSON = WB / "plugins" / "installed_plugins.json"
CACHE_ROOT = WB / "plugins" / "cache" / "my-experts"
BACKUP_ROOT = RUNTIME_DIR / "backup"   # 安装前备份落本机运行态目录，不写仓库

# ONTOLOGY_PLUGIN / FORGE_PLUGIN：两个单专家包的源目录（本机配置 workspace 下各仓的插件目录）
ONTOLOGY_PLUGIN = repo_root(CONFIG, "aquilair-ontology-forge") / "plugins" / "aquilair-ontology-forge"
FORGE_PLUGIN = repo_root(CONFIG, "aquilair-skill-forge") / "plugins" / "aquilair-skill-forge"
# business-hub 走专家团形态，由 install_aquilair_team.py 负责，本脚本不碰

# 拷贝排除：宿主不需要的运行残留与构建产物
COPY_EXCLUDE = {"__pycache__", ".pytest_cache", ".in_use", ".orphaned_at", ".git", ".meta-cache"}
COPY_EXCLUDE_GLOB = ("*.zip", "*.pyc")

RETIRE_IDS = ["aquilair-supply-chain-advisor"]  # 单顾问包已被专家团包取代（技能重叠），只摘登记文件保留
RETIRE_INSTALLED = ["aquilair-supply-chain-advisor@my-experts"]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data, dry: bool) -> None:
    if dry:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ignore(_dir: str, names: list[str]) -> set[str]:
    ignored = {n for n in names if n in COPY_EXCLUDE}
    for pattern in COPY_EXCLUDE_GLOB:
        suffix = pattern.lstrip("*")
        ignored |= {n for n in names if n.endswith(suffix)}
    return ignored


# ===========二、装配三个包===========
def build_fde(stage: Path, dry: bool) -> dict:
    """aquilair-ontology-forge ← ontology 插件目录整体拷贝（插件根即包根；2026-12-01 四名字统一，原 aquilair-fde）。"""
    manifest = read_json(ONTOLOGY_PLUGIN / ".codebuddy-plugin" / "plugin.json")
    if not dry:
        shutil.copytree(ONTOLOGY_PLUGIN, stage, ignore=ignore)
    return manifest


def build_forge(stage: Path, dry: bool) -> dict:
    """aquilair-skill-forge ← aquilair-skill-forge 插件目录整体拷贝（自包含：skills/agents/tools/evals）。"""
    manifest = read_json(FORGE_PLUGIN / ".codebuddy-plugin" / "plugin.json")
    if not dry:
        shutil.copytree(FORGE_PLUGIN, stage, ignore=ignore)
    return manifest


# skill_channel：技能运行时副本走哪个安装登记
#   my-experts      → 本脚本写入 installed_plugins（无独立市场源的包用这条）
#   aquilair-forge  → 由 WorkBuddy 跟随目录市场自动同步（forge 仓库自带 .codebuddy-plugin/marketplace.json），
#                     本脚本只放专家卡副本，不再重复登记安装项，避免同名技能两处加载
SPECS = [
    {"name": "aquilair-ontology-forge", "builder": build_fde, "skill_channel": "my-experts"},
    {"name": "aquilair-skill-forge", "builder": build_forge, "skill_channel": "aquilair-forge"},
]


# ===========三、安装动作===========
def stage_and_install(dry: bool) -> list[dict]:
    staged: list[dict] = []
    stage_root = RUNTIME_DIR / ".stage"   # 装配暂存落本机运行态目录，不写仓库
    if not dry and stage_root.exists():
        shutil.rmtree(stage_root)

    for spec in SPECS:
        stage = stage_root / spec["name"]
        manifest = spec["builder"](stage, dry)
        version = manifest["version"]
        dest_market = MY_EXPERTS / "plugins" / spec["name"]
        dest_cache = CACHE_ROOT / spec["name"] / version
        print(f"[装配] {spec['name']} v{version}")
        if dry:
            print(f"       → {dest_market}")
            print(f"       → {dest_cache}")
        else:
            for dest in (dest_market, dest_cache):
                if dest.exists():
                    shutil.rmtree(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(stage, dest)
            print(f"       → 市场源 {dest_market}")
            print(f"       → 运行时 {dest_cache}")
        staged.append(
            {
                "name": spec["name"],
                "version": version,
                "description": manifest.get("description", ""),
                "dest_cache": dest_cache,
                "skill_channel": spec["skill_channel"],
            }
        )
    return staged


def update_marketplace(staged: list[dict], dry: bool) -> None:
    data = read_json(MARKETPLACE_JSON)
    entries = data.setdefault("plugins", [])
    kept = [e for e in entries if e.get("name") not in RETIRE_IDS]
    for item in staged:
        entry = {
            "name": item["name"],
            "source": f"./plugins/{item['name']}",
            "description": item["description"],
            "version": item["version"],
        }
        for i, existing in enumerate(kept):
            if existing.get("name") == item["name"] or existing.get("source") == entry["source"]:
                kept[i] = entry
                break
        else:
            kept.append(entry)
    data["plugins"] = kept
    write_json(MARKETPLACE_JSON, data, dry)
    print(f"[市场登记] my-experts 条目：{[e['name'] + ' ' + e['version'] for e in kept]}")


def update_experts(dry: bool) -> None:
    ids = read_json(EXPERTS_JSON)
    if not isinstance(ids, list):
        raise SystemExit(f"experts.json 结构异常：{type(ids)}")
    new_ids = [i for i in ids if i not in RETIRE_IDS]
    for spec in SPECS:
        if spec["name"] not in new_ids:
            new_ids.append(spec["name"])
    write_json(EXPERTS_JSON, new_ids, dry)
    print(f"[专家登记] experts.json：{new_ids}")


def update_installed(staged: list[dict], dry: bool) -> None:
    data = read_json(INSTALLED_JSON)
    plugins = data.setdefault("plugins", {})
    for key in RETIRE_INSTALLED:
        if plugins.pop(key, None) is not None:
            print(f"[退役] {key}（副本文件保留，仅摘安装登记）")
    for item in staged:
        key = f"{item['name']}@my-experts"
        if item["skill_channel"] != "my-experts":
            if plugins.pop(key, None) is not None:
                print(f"[清理] {key}（技能改走 {item['skill_channel']} 市场，避免同名技能两处加载）")
            print(f"[技能通道] {item['name']} 技能由 {item['skill_channel']} 市场跟随仓库自动同步，本脚本只放专家卡副本")
            continue
        prev = plugins.get(key, [{}])[0]
        plugins[key] = [
            {
                "scope": "user",
                "installPath": str(item["dest_cache"]),
                "version": item["version"],
                "installedAt": prev.get("installedAt", now_iso()),
                "lastUpdated": now_iso(),
            }
        ]
        print(f"[安装登记] {key} → v{item['version']}")
    write_json(INSTALLED_JSON, data, dry)


def backup(dry: bool) -> None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_ROOT / f"workbuddy-plugin-state-{stamp}"
    if dry:
        print(f"[备份] 将备份三份配置 → {dest}")
        return
    dest.mkdir(parents=True, exist_ok=True)
    for path in (MARKETPLACE_JSON, EXPERTS_JSON, INSTALLED_JSON):
        shutil.copy2(path, dest / path.name)
    print(f"[备份] {dest}")


# ===========四、校验===========
def _frontmatter_name(path: Path) -> tuple[bool, str]:
    """粗读 SKILL.md / agent 的 frontmatter，返回（有 name 行, 是否有 description 行描述）。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False, ""
    if not text.startswith("---"):
        return False, ""
    head = text.split("---", 2)[1] if text.count("---") >= 2 else ""
    has_name = any(line.startswith("name:") for line in head.splitlines())
    has_desc = any(line.startswith("description:") for line in head.splitlines())
    return has_name, "name+description" if has_name and has_desc else ("only-name" if has_name else "missing")


def validate_packages() -> list[str]:
    """按 WorkBuddy 专家包规范校验三个包的结构（CLI validate 在桌面端运行期不可用，故本地自带断言）。"""
    problems: list[str] = []
    for spec in SPECS:
        name = spec["name"]
        root = MY_EXPERTS / "plugins" / name
        manifest_path = root / ".codebuddy-plugin" / "plugin.json"
        if not manifest_path.is_file():
            problems.append(f"{name}: 缺 .codebuddy-plugin/plugin.json")
            continue
        try:
            m = read_json(manifest_path)
        except json.JSONDecodeError as exc:
            problems.append(f"{name}: 清单 JSON 解析失败 {exc}")
            continue
        for key in ("name", "version", "description", "expertType", "agentName", "displayName", "profession"):
            if not m.get(key):
                problems.append(f"{name}: 清单缺字段 {key}")
        if m.get("name") != name:
            problems.append(f"{name}: 清单 name={m.get('name')} 与目录名不一致")
        prompts = m.get("quickPrompts") or []
        if len(prompts) != 3:
            problems.append(f"{name}: quickPrompts 应为 3 条，实际 {len(prompts)}")
        avatar = root / str(m.get("avatar", ""))
        if not avatar.is_file():
            problems.append(f"{name}: 头像缺失 {avatar}")
        elif avatar.stat().st_size > 500 * 1024:
            problems.append(f"{name}: 头像超 500KB（{avatar.stat().st_size // 1024}KB）")
        skills = m.get("skills") or []
        if not skills:
            problems.append(f"{name}: 清单未登记任何技能")
        for entry in skills:
            skill_dir = root / entry
            if not skill_dir.is_dir():
                problems.append(f"{name}: 技能目录缺失 {entry}")
                continue
            ok, detail = _frontmatter_name(skill_dir / "SKILL.md")
            if not ok:
                problems.append(f"{name}: {entry}/SKILL.md frontmatter 异常（{detail}）")
        for entry in m.get("agents") or []:
            agent = root / entry
            if not agent.is_file():
                problems.append(f"{name}: agent 人设缺失 {entry}")
                continue
            ok, detail = _frontmatter_name(agent)
            if not ok:
                problems.append(f"{name}: {entry} frontmatter 无 name（{detail}）")
    return problems


def check() -> int:
    problems: list[str] = []
    mp = {e["name"]: e for e in read_json(MARKETPLACE_JSON).get("plugins", [])}
    ids = read_json(EXPERTS_JSON)
    installed = read_json(INSTALLED_JSON).get("plugins", {})
    for spec in SPECS:
        name = spec["name"]
        manifest_path = MY_EXPERTS / "plugins" / name / ".codebuddy-plugin" / "plugin.json"
        if not manifest_path.is_file():
            problems.append(f"{name}: 市场源缺清单 {manifest_path}")
            continue
        version = read_json(manifest_path)["version"]
        entry = mp.get(name)
        if not entry:
            problems.append(f"{name}: 未登记进 my-experts marketplace.json")
        elif entry.get("version") != version:
            problems.append(f"{name}: marketplace 版本 {entry.get('version')} ≠ 包版本 {version}")
        if name not in ids:
            problems.append(f"{name}: experts.json 缺专家 id")
        cache = CACHE_ROOT / name / version
        if not (cache / ".codebuddy-plugin" / "plugin.json").is_file():
            problems.append(f"{name}: 运行时副本缺 {cache}")
        channel = spec["skill_channel"]
        rec = installed.get(f"{name}@{channel}")
        if not rec or rec[0].get("version") != version:
            problems.append(
                f"{name}: 技能通道 {channel} 的安装登记不是 v{version}"
                + ("（目录市场由 WorkBuddy 自动同步，重启或刷新市场后复跑）" if channel != "my-experts" else "")
            )
    for name in RETIRE_IDS:
        if name in mp or name in ids:
            problems.append(f"{name}: 退役未清干净（仍在 marketplace 或 experts.json）")
    for key in RETIRE_INSTALLED:
        if key in installed:
            problems.append(f"{key}: 退役未清干净（仍在 installed_plugins）")
    problems += validate_packages()
    if problems:
        print("==== 校验不通过 ====")
        for p in problems:
            print(f"  ❌ {p}")
        return 1
    print("==== 校验通过 ====")
    for spec in SPECS:
        name = spec["name"]
        root = MY_EXPERTS / "plugins" / name
        m = read_json(root / ".codebuddy-plugin" / "plugin.json")
        n_skill = len(m.get("skills") or [])
        n_agent = len(m.get("agents") or [])
        print(f"  ✅ {name} v{m['version']}｜技能 {n_skill} 个｜agent {n_agent} 个｜市场源 + 包结构 + 登记 齐")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Aquilair 三插件 → WorkBuddy 安装/更新")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不落盘")
    parser.add_argument("--check", action="store_true", help="只校验安装态")
    parser.add_argument("--no-backup", action="store_true", help="跳过配置备份（自动刷新时用）")
    args = parser.parse_args()

    if args.check:
        return check()

    dry = args.dry_run
    if args.no_backup:
        print("==== 第 1 步：备份（--no-backup 跳过）====")
    else:
        print("==== 第 1 步：备份现有配置 ====")
        backup(dry)
    print("==== 第 2 步：装配并安装三个插件 ====")
    staged = stage_and_install(dry)
    print("==== 第 3 步：登记市场 / 专家 / 安装态 ====")
    update_marketplace(staged, dry)
    update_experts(dry)
    update_installed(staged, dry)
    print("==== 第 4 步：校验 ====")
    if dry:
        print("（dry-run 跳过校验）")
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
