"""把 Aquilair 四个业务域专家按「一域一独立单专家」装进本机 WorkBuddy（只动宿主侧，不改上游仓库）。

架构口径（2026-11-10 用户确认，2026-12-01 hub 仓重组后沿用）：业务域是互不关联的独立专家，
无「供应链」业务关联，跨域编排是伪需求——一域一独立专家，用户直接对话专家。
团队包 aquilair-supply-chain-team（v1.4.x）就此退役。

与 install_aquilair_workbuddy.py 的分工：
  - 那个脚本管单专家包（ontology-forge / skill-forge）；
  - 本脚本管 hub 仓 plugins/ 下四个自包含专家包目录（fnb-inventory-analyst / mfg-transfer-planner /
    launch-poc-advisor / xgimi-supply-demand-balancer），
    源目录即完整包：清单、人设、头像、技能、.mcp.json、知识库快照全部在包内。

素材来源：
  - <本机配置 workspace>/aquilair-business-hub/plugins/<包名>/（安装时点整目录拷贝，
    清单位置 .codebuddy-plugin/plugin.json，不注入、不移位）。

安装动作（幂等，每包三件事）：
  市场源副本 → cache 运行时副本 → 三处登记（my-experts marketplace.json / experts.json / installed_plugins.json）
并退役团队包 aquilair-supply-chain-team 与专家卡形态的 reflow-courier（摘三处登记，文件与历史缓存保留不删）。
第 4 步校验含「行为口径巡检」（2026-11-10 立项，四次口径回退事故驱动）：subprocess 调 hub 仓
tools/check_principles.py——口径锚点与禁词变体以 hub 仓 tools/principles.yaml 为单一事实源，
巡检面由该 yaml 的 surfaces 登记（即四个专家包的人设与技能文件），双端同源不复制维护两份口径数据。

用法：
  python install_aquilair_team.py --dry-run
  python install_aquilair_team.py
  python install_aquilair_team.py --check

位置与配置
──────────
  真本在技能工厂仓 tools/release/（随仓库受 git 管理）；本机配置读 ~/.workbuddy/aquilair-tools/config.ini
  （[local] 节：workspace 工作区根目录、workbuddy_user_id WorkBuddy 用户 id；样例见
  workbuddy-refresh.example.ini）——文件缺失或字段不全直接拒绝执行。安装前备份（backup/）与
  装配暂存（.stage-experts/）写 ~/.workbuddy/aquilair-tools/（本机运行态目录），不写仓库。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from workbuddy_refresh_config import RefreshConfigError, RUNTIME_DIR, experts_json, load_refresh_config, repo_root

# ===========一、路径与四包规格===========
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

# HUB_ROOT：hub 仓本地根目录（本机配置 workspace 下）；HUB_PLUGINS：其插件目录（每个专家包一个自包含目录）
HUB_ROOT = repo_root(CONFIG, "aquilair-business-hub")
HUB_PLUGINS = HUB_ROOT / "plugins"

# 四个独立专家包：源 = HUB_PLUGINS / <包名>（hub 仓 plugins/ 下自包含专家包目录，一域一包，目录名 = 包名 = agentName）
# xgimi-supply-demand-balancer：2026-11-12 随 xgimi-sdb 技能并入 hub（第四域专家）
# reflow-courier：2026-12-01 加入、同日退役——用户裁决改纯技能（plugins/aquilair-reflow，同事在任意专家对话里触发），专家卡形态退役入 RETIRE
EXPERT_NAMES = ["fnb-inventory-analyst", "mfg-transfer-planner", "launch-poc-advisor", "xgimi-supply-demand-balancer"]

COPY_EXCLUDE = {"__pycache__", ".pytest_cache", ".in_use", ".orphaned_at", ".git", ".meta-cache"}
COPY_EXCLUDE_GLOB = ("*.zip", "*.pyc")

# 退役（只摘登记，文件与历史缓存保留不删）：
#   aquilair-supply-chain-advisor：更早退役的单顾问包（保留断言防复发）
#   aquilair-supply-chain-team：团队包，被独立专家包（一域一包）取代（本脚本 v2 口径）
RETIRE_IDS = ["aquilair-supply-chain-advisor", "aquilair-supply-chain-team", "reflow-courier"]
RETIRE_INSTALLED = ["aquilair-supply-chain-advisor@my-experts", "aquilair-supply-chain-team@my-experts", "reflow-courier@my-experts"]

# 口径漂移断言：新包里不该再出现的旧口径。配图口径（旧配图铁律及全部变体）不在此登记——
# 由 principles 闸门按 hub 仓 tools/principles.yaml 的 delivery-shape.stale_variants 统一检测
# （巡检面由该 yaml 的 surfaces 登记，即五个专家包的人设与技能文件），本表只留结构性禁词。
STALE_PATTERNS = {
    r"launch-readiness-diagnosis": "已退役技能名",
    r"aquilair-mcp(?!-servers)": "旧网关名 aquilair-mcp",
    r"\bsandbox\s*[\"']?\s*[:=]": "旧 sandbox 顶层参数（现为 branch）",
    r"run_supply_demand_allocation": "已下线的方案生成工具",
}


def now_iso() -> str:
    utc = datetime.now(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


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


# ===========二、装配独立专家包（一域一包）===========
def build(stage: Path, src: Path) -> None:
    """装配单个专家包到暂存目录（源目录即完整包，纯目录拷贝，不注入、不移位）。

    Args:
        stage: 暂存目录（装配完成后镜像到市场源与运行时两处）。
        src: hub 仓库根下该专家包的源目录（清单已在 .codebuddy-plugin/，装包原样保留）。
    """
    shutil.copytree(src, stage, ignore=ignore)


def install(dry: bool) -> list[dict]:
    """对 hub 仓库根下五个专家包目录逐个执行装配（暂存 → 市场源副本 → 运行时副本）。

    Args:
        dry: True 只打印计划不落盘。
    Returns:
        各包的登记信息列表（name / version / description / dest_cache）。
    """
    staged: list[dict] = []
    stage_root = RUNTIME_DIR / ".stage-experts"   # 装配暂存落本机运行态目录，不写仓库
    if not dry and stage_root.exists():
        shutil.rmtree(stage_root)
    for pkg in EXPERT_NAMES:
        manifest = read_json(HUB_PLUGINS / pkg / ".codebuddy-plugin" / "plugin.json")
        version = manifest["version"]
        dest_market = MY_EXPERTS / "plugins" / pkg
        dest_cache = CACHE_ROOT / pkg / version
        print(f"[装配] {pkg} v{version}（{manifest['expertType']}：独立专家，直接服务用户）")
        if dry:
            print(f"       → {dest_market}")
            print(f"       → {dest_cache}")
        else:
            build(stage_root / pkg, HUB_PLUGINS / pkg)
            for dest in (dest_market, dest_cache):
                if dest.exists():
                    shutil.rmtree(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(stage_root / pkg, dest)
            print(f"       → 市场源 {dest_market}")
            print(f"       → 运行时 {dest_cache}")
        staged.append({"name": pkg, "version": version, "description": manifest.get("description", ""), "dest_cache": dest_cache})
    if not dry and stage_root.exists():
        shutil.rmtree(stage_root)
    return staged


# ===========三、登记===========
def update_marketplace(staged: list[dict], dry: bool) -> None:
    data = read_json(MARKETPLACE_JSON)
    entries = [e for e in data.get("plugins", []) if e.get("name") not in RETIRE_IDS]
    for item in staged:
        entry = {"name": item["name"], "source": f"./plugins/{item['name']}", "description": item["description"], "version": item["version"]}
        for i, existing in enumerate(entries):
            if existing.get("name") == item["name"] or existing.get("source") == entry["source"]:
                entries[i] = entry
                break
        else:
            entries.append(entry)
    data["plugins"] = entries
    write_json(MARKETPLACE_JSON, data, dry)
    print(f"[市场登记] my-experts：{[e['name'] + ' ' + e['version'] for e in entries]}")


def update_experts(staged: list[dict], dry: bool) -> None:
    ids = [i for i in read_json(EXPERTS_JSON) if i not in RETIRE_IDS]
    for item in staged:
        if item["name"] not in ids:
            ids.append(item["name"])
    write_json(EXPERTS_JSON, ids, dry)
    print(f"[专家登记] experts.json：{ids}")


def update_installed(staged: list[dict], dry: bool) -> None:
    data = read_json(INSTALLED_JSON)
    plugins = data.setdefault("plugins", {})
    for key in RETIRE_INSTALLED:
        if plugins.pop(key, None) is not None:
            print(f"[退役] {key}（摘安装登记，文件与历史缓存保留）")
    for item in staged:
        key = f"{item['name']}@my-experts"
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


def backup(dry: bool) -> Path:
    dest = BACKUP_ROOT / f"workbuddy-experts-state-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if dry:
        print(f"[备份] 将备份三份配置 → {dest}")
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    for path in (MARKETPLACE_JSON, EXPERTS_JSON, INSTALLED_JSON):
        shutil.copy2(path, dest / path.name)
    print(f"[备份] {dest}")
    return dest


# ===========四、校验===========
def check_principles() -> list[str]:
    """调用 hub 仓行为口径闸门（口径数据单一事实源为 hub 仓 tools/principles.yaml，巡检面由该 yaml 的 surfaces 登记）。

    Returns:
        问题列表；hub 闸门脚本缺失、调用异常或巡检退出码非零时收集对应问题描述
        （巡检报告全文透传打印，问题计入 check 阻断，不降级放行）。
    """
    # gate：hub 仓行为口径闸门脚本（巡检面即 yaml surfaces 登记的五个专家包人设与技能文件）
    gate = HUB_ROOT / "tools" / "check_principles.py"
    if not gate.is_file():
        return [f"principles 闸门缺失 {gate}（hub 仓 tools/check_principles.py）"]
    cmd = [sys.executable, str(gate)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    except OSError as exc:
        return [f"principles 闸门调用失败：{exc}"]
    if proc.stdout:
        print(proc.stdout, end="")  # 透传巡检报告（====行为口径巡检==== 节）
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr, end="", file=sys.stderr)  # 透传闸门自身报错（如参数/解析失败），便于排障
        return ["principles 行为口径巡检未通过（见上报告：口径漂移或旧口径变体残留，修复后重跑 --check）"]
    return []


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    body = text.split("---", 2)[1]
    fields = {}
    for line in body.splitlines():
        if line.startswith(("name:", "displayName:", "profession:", "maxTurns:", "skills:")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    return fields


def _stale_problems(label: str, text: str) -> list[str]:
    """对一段人设/技能文本扫描旧口径禁词。"""
    return [f"{label} 残留旧口径（{why}）" for pattern, why in STALE_PATTERNS.items() if re.search(pattern, text)]


def validate_package(pkg: str) -> list[str]:
    """按 WorkBuddy 单专家包规范校验一个专家包的结构与登记清单（自带断言，CLI validate 不可用）。

    Args:
        pkg: 包名（同时是目录名与 agentName）。
    Returns:
        问题列表；清单缺失/字段不全/团队残留/技能缺失/旧口径时收集对应问题描述。
    """
    problems: list[str] = []
    root = MY_EXPERTS / "plugins" / pkg
    manifest_path = root / ".codebuddy-plugin" / "plugin.json"
    if not manifest_path.is_file():
        return [f"{pkg}: 缺 .codebuddy-plugin/plugin.json"]
    m = read_json(manifest_path)
    if m.get("name") != pkg:
        problems.append(f"{pkg}: 清单 name={m.get('name')} 与目录名不一致")
    if m.get("expertType") != "agent":
        problems.append(f"{pkg}: expertType 应为 agent（单专家），实际 {m.get('expertType')}")
    # 团队残留断言：单专家包不得再出现团队结构（防降级回团队形态）
    for team_key in ("teamInfo", "memberAgents", "members", "leadAgent"):
        if m.get(team_key):
            problems.append(f"{pkg}: 清单残留团队字段 {team_key}（单专家包不应有）")
    for key in ("name", "version", "description", "displayName", "profession", "agentName", "avatar"):
        if not m.get(key):
            problems.append(f"{pkg}: 清单缺字段 {key}")
    if len(m.get("quickPrompts") or []) != 3:
        problems.append(f"{pkg}: quickPrompts 应为 3 条")
    # 唯一 agent：清单、文件、frontmatter 三处 id 必须对齐
    agent_entries = m.get("agents") or []
    if len(agent_entries) != 1 or Path(agent_entries[0]).stem != m.get("agentName"):
        problems.append(f"{pkg}: agents 应恰 1 条且与 agentName={m.get('agentName')} 一致，实际 {agent_entries}")
    agent_file = root / "agents" / f"{pkg}.md"
    if not agent_file.is_file():
        problems.append(f"{pkg}: 缺人设文件 agents/{pkg}.md")
    else:
        fm = _frontmatter(agent_file)
        if fm.get("name") != pkg:
            problems.append(f"{pkg}: agents/{pkg}.md 的 name={fm.get('name')} 与 id 不一致")
        # skills 是可选项：两宿主都读但语义不同（WorkBuddy 按启动预加载处理，ZCode 按技能白名单处理），
        # 写不写由人设作者按角色定（要用插件外技能的角色不写），不作必填校验
        for field in ("displayName", "profession", "maxTurns"):
            if field not in fm:
                problems.append(f"{pkg}: 人设缺 WorkBuddy 扩展字段 {field}")
        problems += _stale_problems(f"{pkg}: {pkg}", agent_file.read_text(encoding="utf-8"))
    # 头像：存在且 ≤500KB
    avatar = root / str(m.get("avatar", ""))
    if not avatar.is_file():
        problems.append(f"{pkg}: 头像缺失 {avatar}")
    elif avatar.stat().st_size > 500 * 1024:
        problems.append(f"{pkg}: 头像超 500KB（{avatar.stat().st_size // 1024}KB）")
    # 技能齐备 + 旧口径扫描
    skills = m.get("skills") or []
    if not skills:
        problems.append(f"{pkg}: 清单未登记任何技能")
    for entry in skills:
        skill_md = root / entry / "SKILL.md"
        if not skill_md.is_file():
            problems.append(f"{pkg}: 技能缺 {entry}/SKILL.md")
        else:
            problems += _stale_problems(f"{pkg}: {entry}/SKILL.md", skill_md.read_text(encoding="utf-8"))
    # MCP 网关配置：有则必须登记 aquilair-mcp-servers，没有不算错（reflow-courier 不带 .mcp.json）
    if (root / ".mcp.json").is_file():
        servers = (read_json(root / ".mcp.json").get("mcpServers") or {})
        if "aquilair-mcp-servers" not in servers:
            problems.append(f"{pkg}: .mcp.json 未登记 aquilair-mcp-servers")
    return problems


def check() -> int:
    problems: list[str] = []
    mp = {e["name"]: e for e in read_json(MARKETPLACE_JSON).get("plugins", [])}
    ids = read_json(EXPERTS_JSON)
    installed = read_json(INSTALLED_JSON).get("plugins", {})
    versions: dict[str, str] = {}
    for pkg in EXPERT_NAMES:
        manifest_path = MY_EXPERTS / "plugins" / pkg / ".codebuddy-plugin" / "plugin.json"
        if not manifest_path.is_file():
            problems.append(f"{pkg}: 市场源缺清单")
            continue
        version = read_json(manifest_path)["version"]
        versions[pkg] = version
        entry = mp.get(pkg)
        if not entry:
            problems.append(f"{pkg}: 未登记进 my-experts marketplace.json")
        elif entry.get("version") != version:
            problems.append(f"{pkg}: marketplace 版本 {entry.get('version')} ≠ 包版本 {version}")
        if pkg not in ids:
            problems.append(f"{pkg}: experts.json 缺专家卡 id")
        cache = CACHE_ROOT / pkg / version
        if not (cache / ".codebuddy-plugin" / "plugin.json").is_file():
            problems.append(f"{pkg}: 运行时副本缺 {cache}")
        rec = installed.get(f"{pkg}@my-experts")
        if not rec or rec[0].get("version") != version:
            problems.append(f"{pkg}: installed_plugins 登记不是 v{version}")
        problems += validate_package(pkg)
    for name in RETIRE_IDS:
        if name in mp or name in ids:
            problems.append(f"{name}: 退役未清干净（仍在 marketplace 或 experts.json）")
    for key in RETIRE_INSTALLED:
        if key in installed:
            problems.append(f"{key}: 退役未清干净")
    problems += check_principles()
    if problems:
        print("==== 校验不通过 ====")
        for p in problems:
            print(f"  ❌ {p}")
        return 1
    print("==== 校验通过 ====")
    for pkg in EXPERT_NAMES:
        root = MY_EXPERTS / "plugins" / pkg
        m = read_json(root / ".codebuddy-plugin" / "plugin.json")
        # mcp_note：reflow-courier 不带 .mcp.json，有则提示登记、无则如实标注
        mcp_note = "｜.mcp.json 登记 aquilair-mcp-servers" if (root / ".mcp.json").is_file() else "｜无 .mcp.json"
        print(f"  ✅ {pkg} v{versions[pkg]}｜单专家（{m['agentName']}）｜技能 {len(m['skills'])} 个｜头像齐{mcp_note}")
    print(f"  ✅ 结构性禁词零残留（{', '.join(STALE_PATTERNS.values())}；配图口径由 principles 闸门检测）")
    print("  ✅ 行为口径巡检通过（principles.yaml 单一事实源：yaml surfaces 登记的专家包影响面巡检）")
    print(f"  ✅ 退役包登记干净（{', '.join(RETIRE_IDS)} 三处登记零残留，文件与历史缓存保留）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Aquilair 五业务域独立专家 → WorkBuddy 安装/更新")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    dry = args.dry_run
    if args.no_backup:
        print("==== 第 1 步：备份（--no-backup 跳过）====")
    else:
        print("==== 第 1 步：备份现有配置 ====")
        backup(dry)
    print("==== 第 2 步：装配并安装独立专家包（一域一包） ====")
    staged = install(dry)
    print("==== 第 3 步：登记市场 / 专家 / 安装态（团队包同步退役）====")
    update_marketplace(staged, dry)
    update_experts(staged, dry)
    update_installed(staged, dry)
    print("==== 第 4 步：校验 ====")
    if dry:
        print("（dry-run 跳过校验）")
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
