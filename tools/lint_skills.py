"""技能工厂巡检（lint）：对仓库内全部技能资产做结构性体检。

主要 Input：仓库根路径（脚本位于 tools/ 下，自动取上级目录，无需参数）。
主要 Output：控制台中文巡检报告（按技能列 PASS/WARN/FAIL）+ 进程退出码
（存在 ERROR 返回 1，可挂 pre-commit / CI；仅 WARN 返回 0 不阻断）。

机检项（语义项——矛盾/过时/术语漂移——见本仓
plugins/aquilair-skill-forge/skills/aquilair-skill-authoring/references/lint.md 的人工巡检清单）：
  C1  frontmatter name 与目录名一致
  C2  description 含「Use when」触发句式与边界句（not for / 不属于）
  C3  SKILL.md 行数 50~120（触发即全文加载，超限摊薄注意力）
  C4  SKILL.md 引用的 references/*.md 文件存在
  C5  references/ 下无孤儿文件（未被 SKILL.md 提及）
  C6  技能已进 README 技能清单（业务/元技能章节均可）
  C7  插件分发结构（仓库根两宿主市场清单在位且可解析、仓库根不放插件清单、无范围外宿主清单目录
      .claude-plugin 与 .codex-plugin、每个插件有 ZCode 插件清单、两宿主插件清单 name 与 version 同值、
      市场条目 source 指向插件目录且 name 与 version 与插件清单一致）
  C8  业务技能有 evals/<技能名>/ 用例目录
  C9  MCP 服务双向一致（技能提及的服务在 .mcp.json；.mcp.json 无死服务）；
      跨仓描述性提及（提及≠依赖，如元文档描述目标仓连接器）经仓库根 .mcp-crossref.json
      的 services 清单豁免；死豁免条目 WARN 兜底
  C10 业务技能 references 含出处标注（来源：/出处，新纪律渐进达标）
  C11 域知识库健康检查（aquilair-knowledge/sources/ 每域：编译层三件齐
      ——glossary/index/log，且编译层页面含出处标注；无来源页面即发现，代码判定）
  C12 WorkBuddy 技能登记完整性（每个插件的 WorkBuddy 清单 skills 数组、清单 agents 登记的每个人设的
      frontmatter skills 列表，都与该插件 skills/ 目录双向一致；清单 agents 数组与 agents/ 目录双向一致——
      枚举型登记漏一项即装包缺技能、专家不挂载或专家卡不出；ZCode 清单按目录声明，无需登记）
  C13 规范合规（agentskills.io 开放规范，2026-11-03 上收为出厂标准）：
      name 精查（≤64 字符/无大写/无首尾连字符/无连续连字符——C1 只查与目录名一致）、
      description ≤1024、compatibility ≤500 且为字符串、metadata 为 string→string 映射、
      scripts/ 下 .py 脚本含裸交互调用 input(（agent 非交互 shell 会挂死）（以上 ERROR）；
      技能内 evals 双件（evals.json + trigger-queries.json）齐、scripts/ 脚本被 SKILL.md
      「可用脚本」入口提及、.py 脚本超 50 行且无 argparse/sys.argv 等 CLI 痕迹
      （以上 WARN——新建技能必配，存量渐进）
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# LEVEL_ERROR / LEVEL_WARN：问题级别——ERROR 阻断（退出码 1），WARN 仅提示
LEVEL_ERROR = "ERROR"
LEVEL_WARN = "WARN"
# LINE_MIN / LINE_MAX：SKILL.md 行数纪律区间（aquilair-skill-authoring 第 4 步，2026-09-28 上限由 80 调至 120）
LINE_MIN, LINE_MAX = 50, 120
# REF_PATTERN：SKILL.md 中 references 文件引用的提取正则
REF_PATTERN = re.compile(r"references/([\w.-]+\.md)")
# SERVICE_PATTERN：技能文本中 MCP 服务名的提取正则——旧单体 data-service-*（历史文本）与
# 统一网关 aquilair-mcp-servers（2026-11-05 起唯一服务名；同日停用 2026-10-22 迁移期
# 旧名 aquilair-mcp 与 2026-11-03~11-05 双名过渡态）。不用 aquilair-* 通配，
# 避免误匹配技能目录名（aquilair-skill-authoring 等）——后缀 (?:-[a-z0-9]+)* 贪婪匹配
# 保证提取完整服务名而非截断前缀（兼容历史文本中的旧名）
# （对齐 hub 仓 2026-11-05 收敛，双仓副本保持一致）。
SERVICE_PATTERN = re.compile(r"data-service-[a-z0-9-]+|aquilair-mcp(?:-[a-z0-9]+)*")
# NAME_MAX_LEN / DESC_MAX_LEN / COMPAT_MAX_LEN：agentskills.io 开放规范对 frontmatter
# 字段的长度上限（C13 规范合规检查阈值，2026-11-03 上收为出厂标准）
NAME_MAX_LEN = 64
DESC_MAX_LEN = 1024
COMPAT_MAX_LEN = 500
# SCRIPT_INPUT_PATTERN：脚本裸交互调用检查正则（C13 agent-friendly 机检，agentskills.io
# using-scripts 设计九条之一：agent 跑非交互 shell，input() 会挂死整轮调用）——
# 非注释行匹配即报 ERROR；\b 词边界防 my_input( / some_input( 类误报
SCRIPT_INPUT_PATTERN = re.compile(r"\binput\s*\(")
# SCRIPT_CLI_TRACES：CLI 参数化接口的痕迹关键词（C13 agent-friendly 机检——设计九条之
# 「--help 即接口文档」，无 CLI 痕迹则 --help 无从谈起）；任一命中即视为有接口
SCRIPT_CLI_TRACES = ("argparse", "getopts", "click", "sys.argv")
# SCRIPT_MIN_LINES：触发 CLI 痕迹检查的脚本行数门槛（C13）——短工具脚本不强制 CLI 化
SCRIPT_MIN_LINES = 50
# BACKTICK_PATTERN：README 中反引号技能名候选的提取正则
BACKTICK_PATTERN = re.compile(r"`([a-z0-9][a-z0-9-]+)`")
# ZCODE_MARKETPLACE_REL / WORKBUDDY_MARKETPLACE_REL：两宿主市场清单相对仓库根的路径
# （ZCode 读仓库根 marketplace.json，WorkBuddy 读 .codebuddy-plugin/marketplace.json）
ZCODE_MARKETPLACE_REL = Path("marketplace.json")
WORKBUDDY_MARKETPLACE_REL = Path(".codebuddy-plugin") / "marketplace.json"
# ZCODE_PLUGIN_MANIFEST_REL / WORKBUDDY_PLUGIN_MANIFEST_REL：两宿主插件清单相对插件目录的路径
ZCODE_PLUGIN_MANIFEST_REL = Path(".zcode-plugin") / "plugin.json"
WORKBUDDY_PLUGIN_MANIFEST_REL = Path(".codebuddy-plugin") / "plugin.json"
# MARKET_SHARED_FIELDS：两宿主插件清单必须同值的字段（C7 比对项——其余字段文案可按宿主各写）
MARKET_SHARED_FIELDS = ("name", "version")
# FORBIDDEN_MANIFEST_DIRS：范围外宿主的清单目录名（适配范围仅 ZCode 与 WorkBuddy；仓库根与各插件目录内均不得出现）
FORBIDDEN_MANIFEST_DIRS = (".claude-plugin", ".codex-plugin")


@dataclass(frozen=True)
class PluginManifests:
    """一个插件的两宿主插件清单读取结果。

    Input:
        path: 插件目录路径。
        label: 展示标签（报错定位用，如 plugins/aquilair-skill-forge 或「插件根」）。
        zcode: ZCode 插件清单字典；缺失或不可解析为 None。
        workbuddy: WorkBuddy 插件清单字典；无该清单（只进 ZCode 市场）或不可解析为 None。
    Return:
        无（纯数据载体，供 C7 / C12 巡检函数消费）。
    """

    path: Path        # 插件目录路径
    label: str        # 展示标签（报错定位用）
    zcode: dict | None = None       # ZCode 插件清单；缺失或不可解析为 None
    workbuddy: dict | None = None   # WorkBuddy 插件清单；不存在或不可解析为 None


def parse_frontmatter(skill_text: str) -> dict[str, str]:
    """解析 SKILL.md 的 frontmatter 键值对（不引 yaml 依赖，零第三方库）。

    Args:
        skill_text: SKILL.md 全文。
    Returns:
        frontmatter 键值字典；无 frontmatter 时返回空字典。
    """
    if not skill_text.startswith("---"):
        return {}
    # fm_block：首对 --- 之间的 frontmatter 原文
    parts = skill_text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm_block = parts[1]
    result: dict[str, str] = {}
    for line in fm_block.splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            result[key.strip()] = value.strip()
    return result


def scan_frontmatter_metadata(skill_text: str) -> tuple[bool, bool]:
    """扫描 frontmatter 的 metadata 子块，判定规范要求的 string→string 映射形态。

    Args:
        skill_text: SKILL.md 全文。
    Returns:
        (metadata 键是否存在, 是否存在非字符串子值)——后者 True 即违反规范
        （含行内联非空值、列表项等非键值形态的缩进行）。
    """
    if not skill_text.startswith("---"):
        return False, False
    parts = skill_text.split("---", 2)
    if len(parts) < 3:
        return False, False
    present = False
    in_metadata = False
    has_non_string = False
    for line in parts[1].splitlines():
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")):
            # 顶层键行：进入 metadata 块；行内联非空值（metadata: "xxx"）非映射形态
            key, _, inline_value = line.partition(":")
            in_metadata = key.strip() == "metadata"
            if in_metadata:
                present = True
                if inline_value.strip():
                    has_non_string = True
            continue
        if in_metadata and ":" not in line.strip():
            # metadata 子块的缩进行非键值形态（列表项等）——子值非字符串
            has_non_string = True
    return present, has_non_string


def parse_readme_categories(readme_text: str, known_skills: set[str]) -> tuple[set[str], set[str]]:
    """从 README 的业务/元技能两章节解析技能分类（README 是分类唯一事实源）。

    Args:
        readme_text: README.md 全文。
        known_skills: skills/ 下实际存在的技能目录名集合，用于过滤非技能反引号词。
    Returns:
        (业务技能名集合, 元技能名集合)。
    """
    # sections：按标题切分 README，携带各自标题行
    sections = re.split(r"(?m)^#{2,3} .+$", readme_text)
    headings = re.findall(r"(?m)^#{2,3} (.+)$", readme_text)
    business: set[str] = set()
    meta: set[str] = set()
    for heading, body in zip(headings, sections[1:]):
        names = {m for m in BACKTICK_PATTERN.findall(body) if m in known_skills}
        if "业务技能" in heading:
            business |= names
        elif "元技能" in heading:
            meta |= names
    return business, meta


def lint_skill(
    skill_name: str,
    skill_dir: Path,
    skill_text: str,
    is_business: bool,
    mcp_services: set[str],
    evals_dir: Path,
    crossref_services: set[str] | None = None,
) -> list[tuple[str, str, str]]:
    """对单个技能执行 C1~C13 中适用的机检项。

    Args:
        skill_name: 技能名（skills/ 下目录名）。
        skill_dir: 技能目录路径。
        skill_text: SKILL.md 全文。
        is_business: 是否业务技能（元技能豁免 C8/C10）。
        crossref_services: .mcp-crossref.json 登记的跨仓描述性提及服务名（提及≠依赖，豁免 C9 登记）。
        mcp_services: .mcp.json 中登记的服务名集合。
        evals_dir: 仓库 evals 目录路径。
    Returns:
        问题元组列表 (级别, 检查项编号, 中文说明)。
    """
    issues: list[tuple[str, str, str]] = []
    #   1. C1 frontmatter：name 与目录名一致
    frontmatter = parse_frontmatter(skill_text)
    if not frontmatter:
        issues.append((LEVEL_ERROR, "C1", "缺 frontmatter"))
    elif frontmatter.get("name") != skill_name:
        issues.append((LEVEL_ERROR, "C1", f"frontmatter name={frontmatter.get('name')!r} 与目录名 {skill_name!r} 不一致"))
    #   2. C2 description：Use when 触发句式 + 边界句（中英任一）
    description = frontmatter.get("description", "")
    if "Use when" not in description and "use when" not in description.lower():
        issues.append((LEVEL_WARN, "C2", "description 缺「Use when」触发句式"))
    if not ("not for" in description.lower() or "不属于" in description):
        issues.append((LEVEL_WARN, "C2", "description 缺边界句（not for / 不属于）"))
    #   3. C3 行数纪律：50~120 行
    line_count = len(skill_text.splitlines())
    if line_count > LINE_MAX:
        issues.append((LEVEL_ERROR, "C3", f"SKILL.md {line_count} 行，超 {LINE_MAX} 行上限——内容拆 references 按需加载"))
    elif line_count < LINE_MIN:
        issues.append((LEVEL_WARN, "C3", f"SKILL.md 仅 {line_count} 行，低于 {LINE_MIN} 行——确认核心指令齐备"))
    #   4. C4 引用存在性：SKILL.md 引用的 references 文件必须存在
    ref_names = set(REF_PATTERN.findall(skill_text))
    for ref in sorted(ref_names):
        if not (skill_dir / "references" / ref).is_file():
            issues.append((LEVEL_ERROR, "C4", f"引用的 references/{ref} 不存在"))
    #   5. C5 孤儿文件：references/ 下文件至少被 SKILL.md 提及一次
    references_dir = skill_dir / "references"
    if references_dir.is_dir():
        for ref_file in sorted(references_dir.glob("*.md")):
            if ref_file.name not in skill_text:
                issues.append((LEVEL_WARN, "C5", f"references/{ref_file.name} 未被 SKILL.md 提及（孤儿文件，按需加载入口缺失）"))
    if is_business:
        #   6. C8 evals 用例目录：业务技能必须有四类题型用例
        if not (evals_dir / skill_name).is_dir():
            issues.append((LEVEL_ERROR, "C8", f"缺 evals/{skill_name}/ 用例目录"))
        #   7. C10 出处标注：references 至少有一处来源/出处标注（溯源纪律渐进达标）
        has_source_note = False
        has_reference_files = references_dir.is_dir() and any(references_dir.glob("*.md"))
        if references_dir.is_dir():
            for ref_file in references_dir.glob("*.md"):
                content = ref_file.read_text(encoding="utf-8")
                if "来源：" in content or "出处" in content:
                    has_source_note = True
                    break
        if has_reference_files and not has_source_note:
            issues.append((LEVEL_WARN, "C10", "references 无任何出处标注（格式见 aquilair-knowledge/sources/README.md）"))
    #   8. C9 MCP 服务：技能提及的服务必须在 .mcp.json 登记（.mcp-crossref.json 登记的跨仓
    #      描述性提及豁免——元文档描述目标仓连接器属「提及≠依赖」场景；死豁免条目由仓库级检查兜底）
    crossref = crossref_services or set()
    for service in sorted(set(SERVICE_PATTERN.findall(skill_text))):
        if service not in mcp_services and service not in crossref:
            issues.append((LEVEL_ERROR, "C9", f"提及的 MCP 服务 {service} 未在 .mcp.json 登记"))
    #   9. C13 规范合规（agentskills.io 开放规范，2026-11-03 上收）——frontmatter 字段精查
    fm_name = frontmatter.get("name", "")
    if len(fm_name) > NAME_MAX_LEN:
        issues.append((LEVEL_ERROR, "C13", f"frontmatter name {len(fm_name)} 字符，超规范上限 {NAME_MAX_LEN}（agentskills.io）"))
    if re.search(r"[A-Z]", fm_name):
        issues.append((LEVEL_ERROR, "C13", "frontmatter name 含大写字母（规范：小写字母数字与连字符）"))
    if fm_name.startswith("-") or fm_name.endswith("-"):
        issues.append((LEVEL_ERROR, "C13", "frontmatter name 首尾为连字符"))
    if "--" in fm_name:
        issues.append((LEVEL_ERROR, "C13", "frontmatter name 含连续连字符"))
    if len(description) > DESC_MAX_LEN:
        issues.append((LEVEL_ERROR, "C13", f"description {len(description)} 字符，超规范上限 {DESC_MAX_LEN}（agentskills.io）"))
    compatibility = frontmatter.get("compatibility")
    if compatibility is not None:
        if not compatibility:
            # 空值说明 compatibility 写成了多行映射形态——规范要求单行字符串
            issues.append((LEVEL_ERROR, "C13", "compatibility 提供但非单行字符串（规范：string）"))
        elif len(compatibility) > COMPAT_MAX_LEN:
            issues.append((LEVEL_ERROR, "C13", f"compatibility {len(compatibility)} 字符，超规范上限 {COMPAT_MAX_LEN}"))
    meta_present, meta_has_non_string = scan_frontmatter_metadata(skill_text)
    if meta_present and meta_has_non_string:
        issues.append((LEVEL_ERROR, "C13", "metadata 提供但非 string→string 映射（子值须全为字符串）"))
    #  10. C13 技能内 evals 双件（agentskills.io 标准格式，随技能目录分发；新建必配，存量渐进补齐）
    if not (skill_dir / "evals" / "evals.json").is_file():
        issues.append((LEVEL_WARN, "C13", "缺技能内 evals/evals.json（agentskills.io 标准格式，新建技能必配，存量渐进补齐）"))
    if not (skill_dir / "evals" / "trigger-queries.json").is_file():
        issues.append((LEVEL_WARN, "C13", "缺技能内 evals/trigger-queries.json（触发用例集，新建技能必配，存量渐进补齐）"))
    #  11. C13 孤儿脚本：scripts/ 下可执行脚本须有「可用脚本」入口节且逐文件被 SKILL.md 提及
    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        script_files = sorted(p for p in scripts_dir.iterdir() if p.suffix in (".py", ".sh"))
        if script_files and "可用脚本" not in skill_text:
            issues.append((LEVEL_WARN, "C13", "scripts/ 有可执行脚本但 SKILL.md 缺「可用脚本」入口节"))
        for script_file in script_files:
            if script_file.name not in skill_text and script_file.stem not in skill_text:
                issues.append((LEVEL_WARN, "C13", f"scripts/{script_file.name} 未被 SKILL.md 提及（孤儿脚本）"))
            if script_file.suffix != ".py":
                continue
            #  12. C13 脚本 agent-friendly 机检（agentskills.io using-scripts 设计九条之可机检两条）
            # code_lines：剔除 # 注释行后的代码行（注释行的 input( 示例不算实调）
            code_lines = [ln for ln in script_file.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("#")]
            if any(SCRIPT_INPUT_PATTERN.search(ln) for ln in code_lines):
                issues.append((LEVEL_ERROR, "C13", f"scripts/{script_file.name} 含裸交互调用 input(（agent 非交互 shell 会挂死整轮调用——交互输入一律改参数化）"))
            if len(code_lines) > SCRIPT_MIN_LINES and not any(trace in ln for ln in code_lines for trace in SCRIPT_CLI_TRACES):
                issues.append((LEVEL_WARN, "C13", f"scripts/{script_file.name} 代码超 {SCRIPT_MIN_LINES} 行且无 argparse/sys.argv 等 CLI 痕迹（--help 无从谈起，补参数化接口）"))
    return issues


# ===========一、仓库级巡检==========
def _load_manifest(path: Path, label: str, issues: list[tuple[str, str, str]]) -> dict | None:
    """读取并解析一份 JSON 清单，缺失或不可解析时记 C7 ERROR 并返回 None。

    Args:
        path: 清单文件路径。
        label: 展示标签（报错定位用）。
        issues: 仓库级问题列表（就地追加）。
    Returns:
        清单字典；缺失、不可解析或顶层不是对象时为 None。
    """
    if not path.is_file():
        issues.append((LEVEL_ERROR, "C7", f"{label} 缺失：{path.name}"))
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        issues.append((LEVEL_ERROR, "C7", f"{label} JSON 解析失败：{exc}"))
        return None
    if not isinstance(manifest, dict):
        issues.append((LEVEL_ERROR, "C7", f"{label} 顶层须为 JSON 对象"))
        return None
    return manifest


def _check_shared_fields(plugin: PluginManifests, issues: list[tuple[str, str, str]]) -> None:
    """比对一个插件两宿主清单的共有字段是否同值（任一清单缺失或不可解析时跳过）。"""
    if plugin.zcode is None or plugin.workbuddy is None:
        return
    for field in MARKET_SHARED_FIELDS:
        if field not in plugin.zcode:
            issues.append((LEVEL_ERROR, "C7", f"ZCode 插件清单缺字段 {field}：{plugin.label}"))
        elif plugin.zcode[field] != plugin.workbuddy.get(field):
            issues.append((LEVEL_ERROR, "C7", f"两宿主插件清单 {field} 不同值：{plugin.label}"))


def collect_plugins(repo_root: Path, issues: list[tuple[str, str, str]]) -> list[PluginManifests]:
    """发现插件目录并读取各自的两宿主插件清单。

    Args:
        repo_root: 仓库根目录路径（插件安装态为插件根目录）。
        issues: 仓库级问题列表（ZCode 清单缺失或不可解析时就地记 C7 ERROR）。
    Returns:
        插件清单读取结果列表——仓库态为 plugins/ 下含 ZCode 插件清单的子目录（按目录名排序），
        插件安装态（根目录自带 ZCode 插件清单）为根目录本身；均无时为空列表。
    """
    plugins: list[PluginManifests] = []
    plugins_dir = repo_root / "plugins"
    # candidates：待读取的 (插件目录, 展示标签)——仓库态取 plugins/ 下含 ZCode 清单的子目录，否则看根目录自身
    candidates: list[tuple[Path, str]] = [
        (plugin_dir, f"plugins/{plugin_dir.name}")
        for plugin_dir in sorted(plugins_dir.iterdir())
        if plugin_dir.is_dir() and (plugin_dir / ZCODE_PLUGIN_MANIFEST_REL).is_file()
    ] if plugins_dir.is_dir() else []
    if not candidates and (repo_root / ZCODE_PLUGIN_MANIFEST_REL).is_file():
        candidates = [(repo_root, "插件根")]
    for plugin_dir, label in candidates:
        # workbuddy_path：WorkBuddy 插件清单路径（只进 ZCode 市场的插件没有这份清单）
        workbuddy_path = plugin_dir / WORKBUDDY_PLUGIN_MANIFEST_REL
        plugins.append(PluginManifests(
            path=plugin_dir,
            label=label,
            zcode=_load_manifest(plugin_dir / ZCODE_PLUGIN_MANIFEST_REL, f"ZCode 插件清单（{label}）", issues),
            workbuddy=_load_manifest(workbuddy_path, f"WorkBuddy 插件清单（{label}）", issues) if workbuddy_path.is_file() else None,
        ))
    return plugins


def check_plugin_structure(repo_root: Path, plugins: list[PluginManifests], issues: list[tuple[str, str, str]]) -> None:
    """C7 插件分发结构巡检：清单位置、范围外清单目录、两宿主同值字段、市场条目指向。

    Args:
        repo_root: 仓库根目录路径（插件安装态为插件根目录）。
        plugins: collect_plugins 返回的插件清单读取结果列表。
        issues: 仓库级问题列表（就地追加）。
    Returns:
        None。
    """
    # repo_mode：仓库态（插件在 plugins/ 下）还是插件安装态（根目录即插件）——市场清单与根层级规则只对仓库态生效
    repo_mode = (repo_root / "plugins").is_dir()
    #   1. 未发现任何插件清单
    if not plugins:
        issues.append((LEVEL_ERROR, "C7", "未发现任何插件清单（plugins/*/.zcode-plugin/plugin.json 或插件根 .zcode-plugin/plugin.json）"))
    #   2. 范围外宿主清单目录：仓库根与各插件目录内均不得出现
    for base in [repo_root] + [plugin.path for plugin in plugins]:
        for dir_name in FORBIDDEN_MANIFEST_DIRS:
            if (base / dir_name).exists():
                issues.append((LEVEL_ERROR, "C7", f"{dir_name}/ 属范围外宿主清单目录（适配范围仅 ZCode 与 WorkBuddy）：{base}"))
    #   3. 逐插件比对两宿主清单共有字段
    for plugin in plugins:
        _check_shared_fields(plugin, issues)
    if not repo_mode:
        return
    #   4. 仓库根不得有插件清单（仓库根只放市场清单）
    for rel in (ZCODE_PLUGIN_MANIFEST_REL, WORKBUDDY_PLUGIN_MANIFEST_REL):
        if (repo_root / rel).is_file():
            issues.append((LEVEL_ERROR, "C7", f"仓库根不得放插件清单（仓库根只放市场清单）：{rel.as_posix()}"))
    #   5. 两宿主市场清单在位且可解析
    markets: list[tuple[str, dict]] = []
    for host, rel in (("ZCode", ZCODE_MARKETPLACE_REL), ("WorkBuddy", WORKBUDDY_MARKETPLACE_REL)):
        manifest = _load_manifest(repo_root / rel, f"{host} 市场清单", issues)
        if manifest is not None:
            markets.append((host, manifest))
    #   6. 市场条目：source 指向插件目录，name 与 version 与插件 ZCode 清单一致
    # plugin_by_path：插件目录解析路径 -> 插件读取结果（市场条目 source 按解析后路径定位插件）
    plugin_by_path = {plugin.path.resolve(): plugin for plugin in plugins}
    for host, manifest in markets:
        entries = manifest.get("plugins")
        if not isinstance(entries, list):
            issues.append((LEVEL_ERROR, "C7", f"{host} 市场清单 plugins 须为数组"))
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                issues.append((LEVEL_ERROR, "C7", f"{host} 市场清单条目须为对象"))
                continue
            # entry_name：条目插件名（报错定位用）
            entry_name = entry.get("name", "<缺 name>")
            source = entry.get("source")
            if not isinstance(source, str) or not source.startswith("."):
                issues.append((LEVEL_ERROR, "C7", f"{host} 市场条目 {entry_name} 的 source 须为仓库内相对路径（形如 ./plugins/<目录>）"))
                continue
            # plugin：source 相对仓库根解析到的目录所对应的插件（不是插件目录即为悬空条目）
            plugin = plugin_by_path.get((repo_root / source).resolve())
            if plugin is None:
                issues.append((LEVEL_ERROR, "C7", f"{host} 市场条目 {entry_name} 的 source 未指向插件目录（须为含 .zcode-plugin/plugin.json 的目录）：{source}"))
                continue
            if plugin.zcode is None:
                continue
            for field in MARKET_SHARED_FIELDS:
                if entry.get(field) != plugin.zcode.get(field):
                    issues.append((LEVEL_ERROR, "C7", f"{host} 市场条目 {field}={entry.get(field)!r} 与插件清单 {plugin.zcode.get(field)!r} 不一致：{plugin.label}"))


def _skill_dir_names(plugin: PluginManifests) -> set[str]:
    """插件 skills/ 目录下的技能目录名集合（隐藏目录与文件不算技能）。"""
    skills_dir = plugin.path / "skills"
    return {entry.name for entry in skills_dir.iterdir() if entry.is_dir() and not entry.name.startswith(".")} if skills_dir.is_dir() else set()


def _has_frontmatter(text: str) -> bool:
    """判断 markdown 文本是否以 frontmatter 开头（人设文件的特征；README 等说明文档没有）。"""
    return text.startswith("---")


def _read_persona_skills(text: str) -> tuple[bool, set[str]]:
    """读取 agent 人设 frontmatter 的 skills 列表（WorkBuddy 挂载技能声明）。

    Args:
        text: agent 人设全文。
    Returns:
        (是否声明 skills 键, 技能名集合)——兼容流式 `[a, b]` 与块式 `- a` 两种写法；
        无 frontmatter、未闭合或无该键时为 (False, 空集)。
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False, set()
    fm_close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if fm_close is None:
        return False, set()
    fm_lines = lines[1:fm_close]
    for index, line in enumerate(fm_lines):
        if not line.startswith("skills:"):
            continue
        value = line[len("skills:"):].strip()
        if value.startswith("["):
            return True, {part.strip().strip("'\"") for part in value.strip("[]").split(",") if part.strip()}
        # block：块式列表的技能名（紧随其后的缩进 `- 名` 行）
        block: set[str] = set()
        for follow in fm_lines[index + 1:]:
            if follow[:1] not in (" ", "\t") or not follow.strip().startswith("-"):
                break
            block.add(follow.strip()[1:].strip().strip("'\""))
        return True, block
    return False, set()


def check_workbuddy_skills(plugins: list[PluginManifests], issues: list[tuple[str, str, str]]) -> None:
    """C12 WorkBuddy 技能登记巡检：清单与人设的枚举型登记均与技能目录双向一致。

    Args:
        plugins: collect_plugins 返回的插件清单读取结果列表。
        issues: 仓库级问题列表（就地追加）。
    Returns:
        None。
    """
    for plugin in plugins:
        if plugin.workbuddy is None:
            continue  # 只进 ZCode 市场的插件无 WorkBuddy 清单，C12 不适用
        skills = plugin.workbuddy.get("skills")
        if not isinstance(skills, list):
            issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单 skills 须为数组：{plugin.label}"))
            continue
        # actual：插件 skills/ 目录下的技能目录名（技能集合的唯一事实源）
        actual = _skill_dir_names(plugin)
        # listed：清单登记的技能名（条目形如 ./skills/<技能名>，取路径末段）
        listed = {str(item).rstrip("/").split("/")[-1] for item in skills}
        for missing in sorted(actual - listed):
            issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单漏登记技能 {missing}（skills 为枚举型数组）：{plugin.label}"))
        for stale in sorted(listed - actual):
            issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单登记了不存在的技能 {stale}：{plugin.label}"))
        #   人设登记：清单 agents 数组与 agents/ 目录双向一致（漏登记即专家卡不出）
        agents = plugin.workbuddy.get("agents")
        if not isinstance(agents, list):
            issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单 agents 须为数组：{plugin.label}"))
            continue
        # listed_agents / present_agents：清单登记的人设文件与 agents/ 目录下实际存在的人设文件（相对插件目录；
        # 只有带 frontmatter 的 .md 才算人设——README 等说明文档不算，本体仓 agents/ 下就有 README.md）
        listed_agents = {str(item) for item in agents}
        present_agents = {f"./agents/{path.name}" for path in sorted((plugin.path / "agents").glob("*.md")) if _has_frontmatter(path.read_text(encoding="utf-8"))}
        for missing in sorted(present_agents - listed_agents):
            issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单漏登记人设 {missing}（agents 为枚举型数组）：{plugin.label}"))
        #   每个人设的 frontmatter skills 列表（WorkBuddy 挂载技能声明）须与技能目录双向一致
        for agent_rel in sorted(present_agents | listed_agents):
            agent_path = plugin.path / agent_rel
            if not agent_path.is_file():
                issues.append((LEVEL_ERROR, "C12", f"WorkBuddy 插件清单登记的人设文件不存在：{agent_rel}（{plugin.label}）"))
                continue
            has_skills, persona_skills = _read_persona_skills(agent_path.read_text(encoding="utf-8"))
            if not has_skills:
                issues.append((LEVEL_ERROR, "C12", f"人设 {agent_rel} 缺 skills 列表（WorkBuddy 挂载技能声明，枚举型）：{plugin.label}"))
                continue
            for missing in sorted(actual - persona_skills):
                issues.append((LEVEL_ERROR, "C12", f"人设 {agent_rel} 的 skills 列表漏登记技能 {missing}：{plugin.label}"))
            for stale in sorted(persona_skills - actual):
                issues.append((LEVEL_ERROR, "C12", f"人设 {agent_rel} 的 skills 列表登记了不存在的技能 {stale}：{plugin.label}"))


def lint_repo(repo_root: Path) -> tuple[list[dict[str, list[tuple[str, str, str]]]], list[tuple[str, str, str]]]:
    """巡检整个仓库：清点技能资产，逐技能执行机检，并做仓库级一致性检查。

    Args:
        repo_root: 仓库根目录路径。
    Returns:
        (逐技能问题清单 [{技能名: 问题列表}]，仓库级问题列表)。
    """
    #   1. 资产清点与分类事实源读取（仓库态扫 plugins/*/skills，本仓库单插件，写法兼容多插件；
    #      插件态——本脚本随插件分发、位于插件根 tools/ 下——退取插件根 skills/）
    # skill_dirs：技能名 -> 技能目录路径映射，新技能零改动纳入
    skill_dirs: dict[str, Path] = {}
    skills_roots = sorted(p for p in (repo_root / "plugins").glob("*/skills") if p.is_dir())
    if not skills_roots and (repo_root / "skills").is_dir():
        skills_roots = [repo_root / "skills"]
    for skills_root in skills_roots:
        for entry in skills_root.iterdir():
            if entry.is_dir() and not entry.name.startswith("."):
                skill_dirs[entry.name] = entry
    known_skills = set(skill_dirs)
    readme_path = repo_root / "README.md"
    if readme_path.is_file():
        readme_text = readme_path.read_text(encoding="utf-8")
        business, meta = parse_readme_categories(readme_text, known_skills)
    else:
        # 插件态插件根无 README：本插件技能均为元技能，全量按元技能分类，C6 无事实源自然跳过、豁免项照走
        business, meta = set(), set(known_skills)
    # mcp_services：扫全部插件目录 .mcp.json 收集登记服务（本仓库无 MCP 时集合为空，C9 自然跳过）
    mcp_services = set()
    for mcp_path in sorted((repo_root / "plugins").glob("*/.mcp.json")):
        mcp_services |= set(json.loads(mcp_path.read_text(encoding="utf-8")).get("mcpServers", {}))
    # crossref_services：仓库根 .mcp-crossref.json 登记的跨仓描述性提及服务（提及≠依赖，C9 豁免）
    # 形态 {"services": ["<服务名>", ...]}；缺失/解析失败均视为无豁免（fail-closed：C9 恢复严格）；
    # 死豁免条目（未被提及）由下方仓库级检查 WARN 兜底
    crossref_path = repo_root / ".mcp-crossref.json"
    crossref_services: set[str] = set()
    if crossref_path.is_file():
        try:
            crossref_services = set(json.loads(crossref_path.read_text(encoding="utf-8")).get("services", []))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"警告：.mcp-crossref.json 无法解析（{exc}）——按无豁免处理，C9 恢复严格。", file=sys.stderr)
    evals_dir = repo_root / "evals"
    #   2. 逐技能机检（未进 README 任何章节的目录视为业务技能候选，按 C6 报错）
    per_skill: list[dict[str, list[tuple[str, str, str]]]] = []
    repo_issues: list[tuple[str, str, str]] = []
    for skill_name in sorted(known_skills):
        skill_dir = skill_dirs[skill_name]
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            per_skill.append({skill_name: [(LEVEL_ERROR, "C0", "目录缺 SKILL.md，不是合法技能资产")]})
            continue
        is_business = skill_name in business
        issues = lint_skill(skill_name, skill_dir, skill_file.read_text(encoding="utf-8"), is_business, mcp_services, evals_dir, crossref_services)
        if skill_name not in business and skill_name not in meta:
            issues.append((LEVEL_ERROR, "C6", "未进 README 技能清单（业务技能或元技能章节）"))
        per_skill.append({skill_name: issues})
    #   3. 仓库级：.mcp.json 死服务检查（登记的服务必须被至少一个技能提及）
    all_skill_text = "\n".join(
        (skill_dirs[s] / "SKILL.md").read_text(encoding="utf-8")
        for s in sorted(known_skills)
        if (skill_dirs[s] / "SKILL.md").is_file()
    )
    mentioned = set(SERVICE_PATTERN.findall(all_skill_text))
    for service in sorted(mcp_services - mentioned):
        repo_issues.append((LEVEL_WARN, "C9", f".mcp.json 服务 {service} 未被任何技能提及（疑似死服务）"))
    for service in sorted(crossref_services - mentioned):
        repo_issues.append((LEVEL_WARN, "C9", f".mcp-crossref.json 豁免条目 {service} 未被任何技能提及（疑似死豁免，建议删除）"))
    #   4. C11 域知识库健康检查：每域编译层三件齐（glossary/index/log）+ 出处标注抽查
    sources_root = repo_root / "aquilair-knowledge" / "sources"
    if sources_root.is_dir():
        for domain_dir in sorted(p for p in sources_root.iterdir() if p.is_dir()):
            domain = domain_dir.name
            for page in ("glossary.md", "index.md", "log.md"):
                if not (domain_dir / page).is_file():
                    repo_issues.append((LEVEL_WARN, "C11", f"域 {domain} 缺编译层 {page}（渐进达标，见 ingest 流程）"))
            # 编译层知识页必须含出处标注（来源：/出处）——无来源页面即 lint 发现
            for page in ("glossary.md", "overview.md"):
                page_path = domain_dir / page
                if page_path.is_file():
                    content = page_path.read_text(encoding="utf-8")
                    if "来源：" not in content and "出处" not in content:
                        repo_issues.append((LEVEL_WARN, "C11", f"域 {domain} 编译层 {page} 无出处标注"))
    #   5. C7 / C12 插件分发结构巡检：清单位置、范围外清单目录、两宿主同值字段、市场条目指向、WorkBuddy skills 登记
    # plugins：各插件两宿主清单的读取结果（仓库态取 plugins/*，插件安装态取根目录）
    plugins = collect_plugins(repo_root, repo_issues)
    check_plugin_structure(repo_root, plugins, repo_issues)
    check_workbuddy_skills(plugins, repo_issues)
    return per_skill, repo_issues


# ===========二、报告输出与命令行入口==========
def print_report(
    per_skill: list[dict[str, list[tuple[str, str, str]]]],
    repo_issues: list[tuple[str, str, str]],
) -> int:
    """打印中文巡检报告并返回退出码。

    Args:
        per_skill: lint_repo 返回的逐技能问题清单。
        repo_issues: lint_repo 返回的仓库级问题列表。
    Returns:
        进程退出码：存在 ERROR 为 1，否则为 0。
    """
    print("====技能工厂巡检报告====")
    error_total = warn_total = 0
    for entry in per_skill:
        for skill_name, issues in entry.items():
            if not issues:
                print(f"[PASS] {skill_name}")
                continue
            levels = {level for level, _, _ in issues}
            verdict = "FAIL" if LEVEL_ERROR in levels else "WARN"
            print(f"[{verdict}] {skill_name}")
            for level, code, message in issues:
                marker = "❌" if level == LEVEL_ERROR else "⚠️"
                print(f"  {marker} [{level}][{code}] {message}")
                error_total += level == LEVEL_ERROR
                warn_total += level == LEVEL_WARN
    if repo_issues:
        repo_verdict = "FAIL" if any(level == LEVEL_ERROR for level, _, _ in repo_issues) else "WARN"
        print(f"[{repo_verdict}] 仓库级")
        for level, code, message in repo_issues:
            marker = "❌" if level == LEVEL_ERROR else "⚠️"
            print(f"  {marker} [{level}][{code}] {message}")
            error_total += level == LEVEL_ERROR
            warn_total += level == LEVEL_WARN
    # pass_total：无问题技能数，用于汇总行
    pass_total = sum(1 for entry in per_skill for issues in entry.values() if not issues)
    verdict = "不通过（存在 ERROR，须修复后交付）" if error_total else "通过（WARN 不阻断，按需整改）"
    print(f"====巡检汇总====: 技能 {len(per_skill)} 个（PASS {pass_total}）| ERROR {error_total} | WARN {warn_total} | 结论：{verdict}")
    return 1 if error_total else 0


def main() -> int:
    """巡检入口：定位仓库根，执行巡检并打印报告。

    Args:
        无（自动取脚本上级目录为仓库根）。
    Returns:
        进程退出码：存在 ERROR 为 1，否则为 0。
    """
    repo_root = Path(__file__).resolve().parent.parent
    per_skill, repo_issues = lint_repo(repo_root)
    return print_report(per_skill, repo_issues)


if __name__ == "__main__":
    sys.exit(main())
