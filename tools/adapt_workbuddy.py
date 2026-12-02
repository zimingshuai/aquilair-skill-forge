"""双宿主市场适配：生成 ZCode 与 WorkBuddy 两份市场清单、WorkBuddy 插件清单并补 agent 人设扩展键。

主要 Input：工厂仓库根（脚本位于 tools/ 下，自动取上级目录，无需参数）；
插件 ZCode 清单 plugins/aquilair-skill-forge/.zcode-plugin/plugin.json（版本、描述、作者、
homepage、license、keywords 的唯一事实源）。
主要 Output（就地写入，幂等）：
  1. marketplace.json                                  # ZCode 市场清单（仓库根，ZCode 原生读取位置）
  2. .codebuddy-plugin/marketplace.json                # WorkBuddy 市场清单（市场名 aquilair-forge）
  3. plugins/aquilair-skill-forge/.codebuddy-plugin/plugin.json # WorkBuddy 插件清单（skills 目录 + agents 人设）
  4. agents/*.md 的 WorkBuddy Expert 扩展键（displayName / profession 缺则补；skills 列表按技能目录生成——
     技能目录的派生物，漂移即重写；通用 name/description 键保留不动）

用法：
  python tools/adapt_workbuddy.py           # 生成 / 更新（就地写入）
  python tools/adapt_workbuddy.py --check   # 只校验不写：与磁盘现状不一致则退出码 1

设计纪律（2026-11-02 方案 A：插件自包含化；2026-12-02 起只适配 ZCode 与 WorkBuddy 两宿主）：
  - 曾经的「仓库根锚点注入 SKILL.md」机制已删除——机器绝对路径不进版本库、宿主特定内容
    不污染宿主无关源文件。运行时工具链由 tools/sync_plugin_assets.py 以插件内副本承载，
    安装态在插件根 tools/、evals/ 下直接可用。
  - 插件清单落在 plugins/aquilair-skill-forge/ 而非仓库根：仓库根只放市场清单、插件清单只在插件目录内
    （两宿主各自的固定查找位置；仓库根出现 plugin.json 会被 tools/lint_skills.py 的 C7 判为层级错位）。
  - 两份市场清单的条目共用同一构造逻辑，宿主差异（strict、顶层字段）用参数区分；
    license / keywords / version / author / homepage 一律取插件 ZCode 清单，不设第二份常量；
    插件目录内出现 .claude-plugin/ 或 .codex-plugin/ 即守卫报错（防范围外清单回流）；
    ZCode 清单缺失、不可解析或必需字段不齐时直接报错，不用默认值生成清单。
"""

import json
import sys
from pathlib import Path

# ===========一、常量区===========
# PLUGIN_NAME / MARKETPLACE_NAME：双宿主市场与插件标识（沿用既有市场名，便于对齐上游）
PLUGIN_NAME = "aquilair-skill-forge"
MARKETPLACE_NAME = "aquilair-forge"
# PLUGIN_DIR_REL：插件本体相对仓库根的路径（目录名 = 清单 name）
PLUGIN_DIR_REL = Path("plugins") / PLUGIN_NAME
# ZCODE_MANIFEST_REL：插件 ZCode 清单相对路径——插件版本、描述、作者的唯一事实源
ZCODE_MANIFEST_REL = PLUGIN_DIR_REL / ".zcode-plugin" / "plugin.json"
# HOST_ZCODE / HOST_WORKBUDDY：宿主标识（市场清单构造与收集目标的参数）
HOST_ZCODE = "zcode"
HOST_WORKBUDDY = "workbuddy"
# FORBIDDEN_PLUGIN_DIRS：插件目录内禁止存在的范围外清单目录（存在即报错，防回流）
FORBIDDEN_PLUGIN_DIRS = (".claude-plugin", ".codex-plugin")
# MARKETPLACE_VERSION：ZCode 市场清单顶层格式标记（官方市场同款，整数 1；WorkBuddy 清单不写顶层 version）
MARKETPLACE_VERSION = 1
# MARKETPLACE_DESCRIPTION_ZH / MARKETPLACE_DESCRIPTION_EN：两份市场清单共用的市场描述
MARKETPLACE_DESCRIPTION_ZH = "天鹰智能中枢（Aquilair）技能工厂插件市场：业务锻造师——技能工厂六步流水线、评估失败自诊断、域知识库。"
MARKETPLACE_DESCRIPTION_EN = "Aquilair skill factory plugin marketplace: the Skill Smith — six-step skill pipeline, eval failure diagnostics, domain knowledge wiki."
# MARKETPLACE_OWNER：市场持有者（ZCode 清单的 owner 另带 url，取插件 ZCode 清单的 homepage）
MARKETPLACE_OWNER = {"name": "ElitesLand Aquilair", "email": "zishuai@elitesland.com"}
# ENTRY_DISPLAY_NAME / ENTRY_DISPLAY_NAME_I18N：市场条目展示名（沿用原市场清单条目值，不改写）
ENTRY_DISPLAY_NAME = "Aquilair Skill Forge"
ENTRY_DISPLAY_NAME_I18N = {"zh-CN": "Aquilair 业务锻造师"}
# ENTRY_DESCRIPTION / ENTRY_DESCRIPTION_I18N / ENTRY_CATEGORY：市场条目展示文案与类目（沿用原市场清单条目值）
ENTRY_DESCRIPTION = "技能工厂：六步流水线创作、评估失败自诊断与域知识库，供技能开发者产出新业务技能"
ENTRY_DESCRIPTION_I18N = {"zh-CN": "技能工厂元技能：六步流水线创作、评估失败自诊断与域知识库，新业务领域携带 MCP 服务与业务知识进厂"}
ENTRY_CATEGORY = "developer-tools"
# AGENT_FRONTMATTER：agent 人设需补的 WorkBuddy Expert 扩展键（缺则补、已存在不动；通用 name/description 键保留不动）
AGENT_FRONTMATTER = {
    "displayName": "业务锻造师·天工（Skill Smith）",
    "profession": "Aquilair 技能工厂总师 ｜ Aquilair Skill Factory Master",
}
# AGENT_SKILLS_KEY：人设 frontmatter 的 WorkBuddy 挂载技能声明键（值 = 插件 skills/ 目录的技能名列表——派生物，漂移即重写）
AGENT_SKILLS_KEY = "skills"
# AGENT_NAME：专家卡对应的 agent 人设名（agents/ 下唯一人设）
AGENT_NAME = "aquilair-skill-smith"
# EXPERT_META：专家卡字段（对齐 my-experts 市场内 fde 等专家插件的既有惯例）。
# categoryId：2026-12-01 起按 WorkBuddy 官方 15 类目填写（02-Engineering 技术工程，用户拍板）；
# 此前不写是因当时类目表无开发工具项、留空可保「全部」可见。
# avatar 由 tools/make_forge_avatar.py 生成（一次性资产，脚本不重画）；
# tags 各项的 zh 同时派生两份市场清单条目的 tags（与 WorkBuddy 插件清单同源）。
EXPERT_META = {
    "categoryId": "02-Engineering",
    "displayName": {"en": "Aquilair Skill Smith", "zh": "天鹰·业务锻造师"},
    "profession": {"en": "Aquilair Skill Factory Master", "zh": "Aquilair 技能工厂总师"},
    "displayDescription": {
        "en": "Skill factory master for skill developers: runs the six-step pipeline (init, live-probe, scoping, template, wiring, acceptance), diagnoses failed evals into four evidence-backed categories, and ingests domain knowledge bases. Drafts and reports only - the developer owns promotion and release.",
        "zh": "技能工厂总师：六步流水线产出新业务技能，评估失败归因，知识库摄取编译；只产草稿，发布由开发者拍板。",
    },
    "defaultInitPrompt": {
        "zh": "把这个新业务域（MCP 服务 + 业务文档包）接入技能工厂，从立项走到验收",
        "en": "Onboard this new business domain (MCP service + docs) into the skill factory, from init to acceptance.",
    },
    "tags": [
        {"en": "Skill Authoring", "zh": "技能创作"},
        {"en": "Eval Diagnostics", "zh": "评估归因"},
        {"en": "Knowledge Wiki", "zh": "域知识库"},
    ],
    "quickPrompts": [
        {
            "zh": "把这个新业务域（MCP 服务 + 业务文档包）接入技能工厂，从立项走到验收",
            "en": "Onboard this new domain (MCP service + docs) into the skill factory, init to acceptance.",
        },
        {
            "zh": "这轮评估回归有 FAIL，帮我读报告和 transcripts，按四类归因给出反哺建议",
            "en": "This regression has FAILs - read the report and transcripts, attribute them into four categories with evidence.",
        },
        {
            "zh": "为指定技能生成四类题型用例草稿，并陪我逐条复核转正",
            "en": "Generate four-type eval case drafts for a skill and review them with me case by case.",
        },
    ],
}
# WORKBUDDY_CATEGORY：WorkBuddy 插件清单的类目字段（WorkBuddy 侧自有字段，保留现值）
WORKBUDDY_CATEGORY = "开发工具"
# ZCODE_MANIFEST_REQUIRED：插件 ZCode 清单必须齐备的字段（它是两宿主全部清单的事实源，缺任何一项都不生成）
ZCODE_MANIFEST_REQUIRED = ("name", "version", "description", "author", "homepage", "license", "keywords")
# AUTHOR_REQUIRED_KEYS：author 对象必须齐备的子键（WorkBuddy 专家卡要求 author 带 email）
AUTHOR_REQUIRED_KEYS = ("name", "email")


# ===========二、事实源读取与回流守卫===========
def load_zcode_manifest(repo_root: Path) -> dict:
    """读取插件 ZCode 清单并校验必需字段齐备（它是两宿主全部清单的唯一事实源）。

    Args:
        repo_root: 工厂仓库根路径。
    Returns:
        清单字典。
    Raises:
        SystemExit: 清单文件缺失、JSON 不可解析、顶层不是对象或必需字段不齐时中文报错并终止
            （事实源不完整就不生成任何清单，不用默认值凑出一份坏清单）。
    """
    # manifest_path：插件 ZCode 清单路径；rel：报错用的仓库相对路径
    manifest_path = repo_root / ZCODE_MANIFEST_REL
    rel = ZCODE_MANIFEST_REL.as_posix()
    if not manifest_path.is_file():
        raise SystemExit(f"[错误] 插件 ZCode 清单缺失：{rel}——它是两宿主清单的唯一事实源，请先补齐再重跑适配")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"[错误] 插件 ZCode 清单不可解析：{rel}（{type(exc).__name__}: {exc}）") from exc
    if not isinstance(manifest, dict):
        raise SystemExit(f"[错误] 插件 ZCode 清单顶层不是 JSON 对象：{rel}")
    #   1. 必需字段逐个断言（空值等同缺失）
    missing = [field for field in ZCODE_MANIFEST_REQUIRED if not manifest.get(field)]
    # author：作者对象，须含 name 与 email（WorkBuddy 专家卡硬要求）
    author = manifest.get("author")
    if not isinstance(author, dict):
        missing.append("author（须为对象）")
    else:
        missing.extend(f"author.{key}" for key in AUTHOR_REQUIRED_KEYS if not author.get(key))
    if missing:
        raise SystemExit(f"[错误] 插件 ZCode 清单必需字段不齐：{rel} 缺 {missing}——请先补齐再重跑适配")
    return manifest


def read_version(repo_root: Path) -> str:
    """从插件 ZCode 清单读取插件版本，保证两宿主清单版本同源。

    Args:
        repo_root: 工厂仓库根路径。
    Returns:
        版本号字符串。
    Raises:
        SystemExit: 插件 ZCode 清单不可用或缺 version 时（由 load_zcode_manifest 抛出）。
    """
    return load_zcode_manifest(repo_root)["version"]


def assert_no_foreign_manifests(plugin_dir: Path) -> None:
    """生成前守卫：断言插件目录内不存在范围外宿主的清单目录。

    Args:
        plugin_dir: 插件根目录。
    Raises:
        SystemExit: 存在 .claude-plugin/ 或 .codex-plugin/ 目录时中文报错并终止
            （两宿主结构只保留 .zcode-plugin 与 .codebuddy-plugin，防范围外清单回流）。
    """
    # leftover：插件目录内实际存在的范围外清单目录名列表
    leftover = [name for name in FORBIDDEN_PLUGIN_DIRS if (plugin_dir / name).is_dir()]
    if leftover:
        raise SystemExit(
            f"[错误] 插件目录存在范围外清单目录 {leftover}（{plugin_dir.as_posix()}）——"
            "两宿主结构只保留 .zcode-plugin 与 .codebuddy-plugin，请先删除回流目录再重跑适配"
        )


# ===========三、agent 扩展键===========
def list_skill_names(plugin_dir: Path) -> list[str]:
    """列出插件 skills/ 目录下的技能名（WorkBuddy 清单 skills 数组与人设 skills 列表共用的唯一事实源）。

    Args:
        plugin_dir: 插件根目录路径。
    Returns:
        排序后的技能目录名列表（只收普通目录——*.zip 为文件、点开头为隐藏目录，均排除）。
    """
    return sorted(p.name for p in (plugin_dir / "skills").iterdir() if p.is_dir() and not p.name.startswith("."))


def ensure_agent_frontmatter(text: str, skill_names: list[str]) -> str:
    """为 agent 人设补齐 WorkBuddy Expert 扩展键，并把 skills 列表对齐到技能目录。

    displayName / profession 缺则补、已存在不动；skills 列表是技能目录的派生物——人设不手工
    维护第二份技能清单：缺则补，已有但与技能目录不一致则整行重写（流式列表，与 hub 专家包
    人设同形；块式多行列表一并折叠为单行）。

    Args:
        text: agent 人设全文。
        skill_names: 插件 skills/ 目录下的技能名（list_skill_names 的结果）。
    Returns:
        变换后的全文；无 frontmatter 或未闭合时原文返回。
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    try:
        fm_close = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return text
    fm_lines = lines[1:fm_close]  # frontmatter 内部行（不含两条分隔线）
    #   1. 缺则补的扩展键（已存在的键不动）
    present_keys = {line.partition(":")[0] for line in fm_lines}
    fm_lines += [f"{key}: {value}\n" for key, value in AGENT_FRONTMATTER.items() if key not in present_keys]
    #   2. skills 列表：技能目录的派生物——缺则追加，已有（含块式续行）则整体替换为按技能目录生成的单行
    skills_line = f"{AGENT_SKILLS_KEY}: [{', '.join(skill_names)}]\n"
    start = next((i for i, line in enumerate(fm_lines) if line.startswith(f"{AGENT_SKILLS_KEY}:")), None)
    if start is None:
        fm_lines.append(skills_line)
    else:
        # end：skills 键在 frontmatter 内的结束行（下一行顶格即结束；缩进行是块式列表的续行）
        end = start + 1
        while end < len(fm_lines) and fm_lines[end][:1] in (" ", "\t"):
            end += 1
        fm_lines[start:end] = [skills_line]
    return "".join(lines[:1] + fm_lines + lines[fm_close:])


# ===========四、清单构造===========
def build_plugin_manifest(repo_root: Path) -> dict:
    """构造 WorkBuddy 插件清单（专家卡 + skills/agents 显式登记）。

    版本、描述、作者、homepage、license、keywords 全部取自插件 ZCode 清单（唯一事实源）；
    category 为 WorkBuddy 侧自有字段，取 WORKBUDDY_CATEGORY 常量。

    Args:
        repo_root: 工厂仓库根路径。
    Returns:
        插件清单字典。skills/agents 用显式数组：专家卡按数组渲染技能列表；
        新增技能后重跑本脚本即自动续入。avatar 缺失时不写字段（专家卡退化为默认头像）。
    """
    # source：插件 ZCode 清单字典（唯一事实源，必需字段已由 load_zcode_manifest 校验齐备）
    source = load_zcode_manifest(repo_root)
    plugin_dir = repo_root / PLUGIN_DIR_REL
    # skill_names / agent_names：skills 与 agents 下的显式登记名列表（排序保证生成物稳定）
    skill_names = list_skill_names(plugin_dir)
    agent_names = sorted(p.stem for p in (plugin_dir / "agents").glob("*.md"))
    agent_name = AGENT_NAME if AGENT_NAME in agent_names else (agent_names[0] if agent_names else None)
    manifest = {
        "name": PLUGIN_NAME,
        "version": source["version"],
        "description": source["description"],
        "author": dict(source["author"]),
        "homepage": source["homepage"],
        "keywords": list(source["keywords"]),
        "category": WORKBUDDY_CATEGORY,
        "license": source["license"],
        "skills": [f"./skills/{name}" for name in skill_names],
        "agents": [f"./agents/{name}.md" for name in agent_names],
        "plugin": PLUGIN_NAME,
        "categoryId": EXPERT_META["categoryId"],
        "displayName": EXPERT_META["displayName"],
        "profession": EXPERT_META["profession"],
        "displayDescription": EXPERT_META["displayDescription"],
        "defaultInitPrompt": EXPERT_META["defaultInitPrompt"],
        "tags": EXPERT_META["tags"],
        "quickPrompts": EXPERT_META["quickPrompts"],
    }
    if agent_name:
        manifest["expertType"] = "agent"
        manifest["agentName"] = agent_name
    if (plugin_dir / "avatars" / "expert.png").is_file():
        manifest["avatar"] = "avatars/expert.png"
    return manifest


def build_marketplace_entry(zcode_manifest: dict, host: str) -> dict:
    """构造两份市场清单共用的单个插件条目（宿主差异用参数区分，不复制两套逻辑）。

    Args:
        zcode_manifest: 插件 ZCode 清单字典（版本 / 作者 / homepage 的唯一事实源）。
        host: 宿主标识——HOST_WORKBUDDY 时在条目末尾写 strict: true，其余字段两宿主相同。
    Returns:
        市场条目字典（字段顺序即两份清单的落盘顺序）。
    Raises:
        ValueError: host 不是支持的宿主标识时报错（防拼写错误静默走错分支）。
    """
    if host not in (HOST_ZCODE, HOST_WORKBUDDY):
        raise ValueError(f"未支持的宿主标识: {host!r}（仅支持 {HOST_ZCODE} / {HOST_WORKBUDDY}）")
    #   1. license / keywords：两宿主都取 ZCode 清单（WorkBuddy 插件清单同样由它生成，三处同源）
    license_value = zcode_manifest["license"]
    keywords_value = zcode_manifest["keywords"]
    #   2. 共用条目字段：展示文案沿用原市场清单条目值；tags 取专家卡各项的 zh
    entry = {
        "name": PLUGIN_NAME,
        "source": f"./{PLUGIN_DIR_REL.as_posix()}",
        "displayName": ENTRY_DISPLAY_NAME,
        "displayName_i18n": dict(ENTRY_DISPLAY_NAME_I18N),
        "description": ENTRY_DESCRIPTION,
        "description_i18n": dict(ENTRY_DESCRIPTION_I18N),
        "version": zcode_manifest["version"],
        "author": dict(zcode_manifest["author"]),
        "homepage": zcode_manifest["homepage"],
        "repository": zcode_manifest["homepage"],
        "license": license_value,
        "keywords": list(keywords_value),
        "category": ENTRY_CATEGORY,
        "tags": [tag["zh"] for tag in EXPERT_META["tags"]],
    }
    #   3. 宿主差异：WorkBuddy 市场条目显式写 strict: true（CodeBuddy 官方市场写法）
    if host == HOST_WORKBUDDY:
        entry["strict"] = True
    return entry


def build_marketplace(repo_root: Path, host: str) -> dict:
    """构造指定宿主的市场清单（两份共用条目构造，顶层字段按宿主规格区分）。

    Args:
        repo_root: 工厂仓库根路径。
        host: 宿主标识——HOST_ZCODE 产仓库根 ZCode 市场清单（顶层带 version: 1、
            description_i18n 与 owner.url）；HOST_WORKBUDDY 产 .codebuddy-plugin 市场清单
            （顶层不带 version，条目带 strict: true）。
    Returns:
        市场清单字典。
    """
    zcode_manifest = load_zcode_manifest(repo_root)
    # homepage：取插件 ZCode 清单 homepage，供 ZCode 市场 owner.url 使用
    homepage = zcode_manifest["homepage"]
    entry = build_marketplace_entry(zcode_manifest, host)
    if host == HOST_ZCODE:
        return {
            "name": MARKETPLACE_NAME,
            "version": MARKETPLACE_VERSION,
            "description": MARKETPLACE_DESCRIPTION_ZH,
            "description_i18n": {"en": MARKETPLACE_DESCRIPTION_EN, "zh-CN": MARKETPLACE_DESCRIPTION_ZH},
            "owner": {**MARKETPLACE_OWNER, "url": homepage},
            "plugins": [entry],
        }
    return {
        "name": MARKETPLACE_NAME,
        "description": MARKETPLACE_DESCRIPTION_ZH,
        "owner": dict(MARKETPLACE_OWNER),
        "plugins": [entry],
    }


# ===========五、目标收集与入口===========
def collect_targets(repo_root: Path) -> list[tuple[Path, str, bool]]:
    """收集待写入文件清单（两份市场清单 + WorkBuddy 插件清单 + agent 扩展键）。

    Args:
        repo_root: 工厂仓库根路径。
    Returns:
        (目标路径, 期望内容, 是否 agent 人设) 列表——期望内容已按规则变换完毕。
    Raises:
        SystemExit: 插件目录内存在范围外清单目录时终止（防回流守卫，校验与生成都生效）。
    """
    plugin_dir = repo_root / PLUGIN_DIR_REL
    #   1. 防回流守卫：两宿主结构不允许 .claude-plugin / .codex-plugin 目录
    assert_no_foreign_manifests(plugin_dir)
    targets: list[tuple[Path, str, bool]] = []
    #   2. agent 人设：补 WorkBuddy Expert 扩展键并对齐 skills 列表（skills 列表为技能目录派生物——漂移即重写）
    # skill_names：插件 skills/ 目录的技能名列表（人设 skills 列表的生成依据）
    skill_names = list_skill_names(plugin_dir)
    for path in sorted(plugin_dir.glob("agents/*.md")):
        text = path.read_text(encoding="utf-8")
        targets.append((path, ensure_agent_frontmatter(text, skill_names), True))
    #   3. 两份市场清单 + WorkBuddy 插件清单：同一生成机制，宿主差异用参数区分
    for rel, payload in (
        (Path("marketplace.json"), build_marketplace(repo_root, HOST_ZCODE)),
        (Path(".codebuddy-plugin") / "marketplace.json", build_marketplace(repo_root, HOST_WORKBUDDY)),
        (PLUGIN_DIR_REL / ".codebuddy-plugin" / "plugin.json", build_plugin_manifest(repo_root)),
    ):
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        targets.append((repo_root / rel, text, False))
    return targets


def main() -> int:
    """适配入口：生成两份市场清单与插件清单并注入 agent 扩展键；--check 模式只比对不写入。

    Args:
        无（自动取脚本上级目录为仓库根；--check 为唯一开关）。
    Returns:
        进程退出码：--check 模式下有漂移返回 1，否则 0。
    """
    repo_root = Path(__file__).resolve().parent.parent
    check_only = "--check" in sys.argv[1:]
    drift: list[str] = []
    for path, expected, _ in collect_targets(repo_root):
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        rel = path.relative_to(repo_root).as_posix()
        if current == expected:
            continue
        if check_only:
            drift.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(expected, encoding="utf-8", newline="\n")
        print(f"[写入] {rel}")
    if check_only:
        for rel in drift:
            print(f"[漂移] {rel}")
        print(f"====双宿主适配自检====: 漂移 {len(drift)} 个 | 结论：{'不一致，请重跑适配' if drift else '一致'}")
        return 1 if drift else 0
    print(f"====双宿主适配完成====: 工厂仓库根 {repo_root.as_posix()} | 市场 {MARKETPLACE_NAME}（ZCode 根清单 + WorkBuddy 清单）| 插件 {PLUGIN_NAME}@{read_version(repo_root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
