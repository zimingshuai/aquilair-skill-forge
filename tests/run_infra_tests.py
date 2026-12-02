"""插件基础设施测试：自动发现全部技能并逐项断言分发 zip 的结构正确性。

主要 Input：plugins/*/skills/ 双插件目录下的全部技能目录（自动发现，新技能零改动自动纳入）。
主要 Output：中文逐技能逐断言 PASS/FAIL/SKIP 报告（====基础设施测试通过/失败==== 定界）；
进程退出码全过为 0、任一 FAIL 为 1。全程仅在系统临时目录构造打包副本，不在仓库内写任何文件。
"""

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import yaml

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，需注入导入路径以引用打包器
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tools.pack_skill import PACK_ITEMS, pack_skill

# SKILL_ROOTS：被测技能所在的全部 skills 目录（plugins/<插件>/skills，双插件结构）
SKILL_ROOTS = sorted(
    (p for p in (REPO_ROOT / "plugins").glob("*/skills") if p.is_dir()),
    key=lambda p: p.parent.name,
)


# ===========一、技能发现与 frontmatter 解析==========
def discover_skills(skills_dir: Path) -> list[str]:
    """自动发现技能目录名列表。

    Args:
        skills_dir: 技能所在的 skills 目录路径（plugins/<插件>/skills）。
    Returns:
        排序后的技能目录名列表；仅收录普通目录——*.zip 为文件天然被
        is_dir 排除，点开头目录（隐藏目录）显式排除，新技能零改动自动纳入。
    """
    # names：候选目录名列表（zip 产物是文件，is_dir 已排除）
    names = [
        entry.name
        for entry in skills_dir.iterdir()
        if entry.is_dir() and not entry.name.startswith(".")
    ]
    return sorted(names)


def _parse_frontmatter(skill_md: Path) -> dict:
    """解析 SKILL.md 顶部的 YAML frontmatter。

    Args:
        skill_md: SKILL.md 文件路径。
    Returns:
        frontmatter 键值字典。
    Raises:
        ValueError: 缺少起始/结束分隔线、YAML 解析失败或内容不是键值结构。
    """
    # lines：SKILL.md 全文按行拆分（utf-8 与仓库现状一致）
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("缺少 frontmatter 起始分隔线 ---")
    try:
        # end_index：结束分隔线所在行号（从第 2 行起找，跳过首行自身）
        end_index = next(
            index for index in range(1, len(lines)) if lines[index].strip() == "---"
        )
    except StopIteration as exc:
        raise ValueError("缺少 frontmatter 结束分隔线 ---") from exc
    # block：两条分隔线之间的 YAML 文本
    block = "\n".join(lines[1:end_index])
    try:
        parsed = yaml.safe_load(block)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 解析失败: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"frontmatter 不是键值结构: {type(parsed).__name__}")
    return parsed


# ===========二、单技能断言组==========
@dataclass
class CheckResult:
    """单条断言的执行结果。

    Input:
        label: 断言标签（含规格编号 a-h，中文短语）。
        ok: 断言结论；True 通过、False 失败、None 跳过（规格允许的前置不满足场景）。
        detail: 结果补充说明（中文，含失败证据）。
    """

    label: str
    ok: bool | None
    detail: str


def check_skill(skill_name: str, skills_dir: Path) -> list[CheckResult]:
    """对单个技能执行规格 a-h 全部结构断言。

    Args:
        skill_name: 技能目录名。
        skills_dir: 仓库 skills 目录路径。
    Returns:
        逐条断言结果列表，顺序对应规格 a-h；条目自身失败不阻断后续断言，
        仅在其产物（frontmatter / zip）缺失时，依赖它的断言如实记 FAIL。
    """
    # results：断言结果累积列表
    results: list[CheckResult] = []
    # skill_dir / skill_md：被测技能目录与其 SKILL.md 路径
    skill_dir = skills_dir / skill_name
    skill_md = skill_dir / "SKILL.md"

    #   1. 断言 a：SKILL.md 存在且 YAML frontmatter 可解析
    # frontmatter：解析成功后的键值字典；失败时保持空 dict，让 b/c 自然失败
    frontmatter: dict = {}
    if not skill_md.is_file():
        results.append(
            CheckResult("a-SKILL.md存在且frontmatter可解析", False, f"文件缺失: {skill_md}")
        )
    else:
        try:
            frontmatter = _parse_frontmatter(skill_md)
            results.append(CheckResult("a-SKILL.md存在且frontmatter可解析", True, "frontmatter 已解析"))
        except ValueError as exc:
            results.append(CheckResult("a-SKILL.md存在且frontmatter可解析", False, str(exc)))

    #   2. 断言 b：frontmatter name 与目录名一致
    # fm_name：frontmatter 声明的技能名（缺失时为 None，自然判 FAIL）
    fm_name = frontmatter.get("name")
    results.append(
        CheckResult(
            "b-name与目录名一致",
            fm_name == skill_name,
            f"frontmatter.name={fm_name!r}, 目录名={skill_name!r}",
        )
    )

    #   3. 断言 c：description 含 Use when 触发句式（大小写不敏感）且 license 存在
    # description / license_value：触发描述与许可证字段
    description = frontmatter.get("description")
    license_value = frontmatter.get("license")
    # has_trigger：触发句式标记检测结果
    has_trigger = isinstance(description, str) and "use when" in description.lower()
    results.append(
        CheckResult(
            "c-描述含Use when且license存在",
            has_trigger and license_value not in (None, ""),
            f"含Use when={has_trigger}, license={license_value!r}",
        )
    )

    #   4. 断言 d：系统临时目录构造 skills 副本（仅复制被测技能）并成功打包出 zip
    # names：zip 内条目路径列表；打包失败时保持 None，e-h 据此判 FAIL
    names: list[str] | None = None
    # zip_error：打包失败时的异常说明（含类型与消息，不掩盖）
    zip_error = ""
    try:
        with tempfile.TemporaryDirectory(prefix="infra-tests-") as tmp_dir:
            # tmp_skills：系统临时目录中的 skills 副本根目录（零仓库污染）
            tmp_skills = Path(tmp_dir) / "skills"
            tmp_skills.mkdir()
            shutil.copytree(skill_dir, tmp_skills / skill_name)
            # zip_path：打包器产出的分发 zip 路径（位于临时目录内）
            zip_path = pack_skill(skill_name, tmp_skills)
            with zipfile.ZipFile(zip_path) as zf:
                names = zf.namelist()
        results.append(
            CheckResult("d-临时副本打包出zip", True, f"zip 条目数={len(names or [])}")
        )
    except Exception as exc:  # 宽捕获是断言 d 的检验对象：打包器任何异常都构成失败证据
        zip_error = f"{type(exc).__name__}: {exc}"
        results.append(CheckResult("d-临时副本打包出zip", False, zip_error))

    #   5. 断言 e-h：zip 结构检查；打包未产出 zip 时无对象可查，如实逐条记 FAIL
    if names is None:
        for label in (
            "e-zip首层恰含SKILL.md",
            "f-无pycache与pyc条目",
            "g-路径全为正斜杠",
            "h-可选目录一致性",
        ):
            results.append(CheckResult(label, False, f"打包未产出 zip: {zip_error}"))
        return results

    # top_levels：namelist 首层名集合（用于检测外层同名文件夹包裹）
    top_levels = {entry.split("/")[0] for entry in names}
    results.append(
        CheckResult(
            "e-zip首层恰含SKILL.md",
            "SKILL.md" in names and skill_name not in top_levels,
            f"首层条目集合={sorted(top_levels)}",
        )
    )

    # pyc_entries：命中的缓存类条目（__pycache__ 目录内或 .pyc 后缀）
    pyc_entries = [
        entry
        for entry in names
        if "__pycache__" in entry.split("/") or entry.endswith(".pyc")
    ]
    results.append(
        CheckResult("f-无pycache与pyc条目", not pyc_entries, f"命中缓存条目={pyc_entries[:3]}")
    )

    # backslash_entries：含反斜杠的问题条目（Windows 路径分隔符泄漏）
    backslash_entries = [entry for entry in names if "\\" in entry]
    results.append(
        CheckResult("g-路径全为正斜杠", not backslash_entries, f"命中反斜杠条目={backslash_entries[:3]}")
    )

    #   6. 断言 h：PACK_ITEMS 可选目录一致性——源目录存在则 zip 必含其条目，全部缺席才跳过
    # optional_items：打包清单中的可选目录项（SKILL.md 已由断言 e 覆盖）
    optional_items = [item for item in PACK_ITEMS if item != "SKILL.md"]
    # present_dirs：技能源目录中实际存在的可选清单目录
    present_dirs = [item for item in optional_items if (skill_dir / item).is_dir()]
    # missing_dirs：源目录存在但 zip 中无任何条目的清单目录（真实缺陷信号）
    missing_dirs = [
        item
        for item in present_dirs
        if not any(entry.startswith(f"{item}/") for entry in names)
    ]
    if not present_dirs:
        results.append(CheckResult("h-可选目录一致性", None, "技能无任何可选清单目录，按规格跳过"))
    else:
        results.append(
            CheckResult(
                "h-可选目录一致性",
                not missing_dirs,
                f"源目录存在={present_dirs}, 打包缺席={missing_dirs}",
            )
        )

    #   7. 断言 i：知识库随包分发——真实仓库根打包必含 aquilair-knowledge/sources/ 条目
    # （断言 d 用临时 skills 目录隔离，天然无知识库可收；本项专验收录功能本身。
    #   zip 产物落在真实 skills/ 下且已被 .gitignore 排除，零仓库污染）
    # knowledge_entries：zip 中知识库源文档区条目
    knowledge_entries = []
    try:
        real_zip_path = pack_skill(skill_name, skill_dir.parent)
        with zipfile.ZipFile(real_zip_path) as zf:
            knowledge_entries = [
                entry for entry in zf.namelist() if entry.startswith("aquilair-knowledge/sources/")
            ]
        results.append(
            CheckResult(
                "i-知识库随包分发",
                bool(knowledge_entries),
                f"知识库条目数={len(knowledge_entries)}",
            )
        )
    except Exception as exc:  # 打包器任何异常都构成失败证据，不掩盖
        results.append(
            CheckResult("i-知识库随包分发", False, f"{type(exc).__name__}: {exc}")
        )
    return results


# ===========三、市场清单校验（两份市场清单按规格逐条断言）===========
# MARKET_HOSTS：两份市场清单的宿主标识（校验顺序即报告顺序）
MARKET_HOSTS = ("zcode", "workbuddy")
# MARKET_PATHS：两份市场清单路径（仓库相对）——ZCode 市场在仓库根，WorkBuddy 市场在 .codebuddy-plugin/ 下
MARKET_PATHS = {
    "zcode": Path("marketplace.json"),
    "workbuddy": Path(".codebuddy-plugin") / "marketplace.json",
}
# PLUGIN_MANIFEST_DIRS：同宿主插件清单所在目录名（plugins/<插件>/<该目录>/plugin.json）
PLUGIN_MANIFEST_DIRS = {"zcode": ".zcode-plugin", "workbuddy": ".codebuddy-plugin"}
# MARKET_TOP_FIELDS：市场清单顶层必需字段（ZCode 另有 version 与 description_i18n；WorkBuddy 不写顶层 version）
MARKET_TOP_FIELDS = {
    "zcode": ("name", "version", "description", "description_i18n", "owner", "plugins"),
    "workbuddy": ("name", "description", "owner", "plugins"),
}
# OWNER_REQUIRED_FIELDS：owner 对象必需字段（仅 ZCode 要求 url 指向仓库主页）
OWNER_REQUIRED_FIELDS = {"zcode": ("name", "email", "url"), "workbuddy": ("name", "email")}
# MARKET_I18N_LANGS：顶层 description_i18n 必需语言键（仅 ZCode 清单有该字段）
MARKET_I18N_LANGS = ("en", "zh-CN")
# ENTRY_REQUIRED_FIELDS：市场条目必需字段（两宿主公共；WorkBuddy 条目另需 strict）
ENTRY_REQUIRED_FIELDS = (
    "name", "source", "displayName", "displayName_i18n", "description", "description_i18n",
    "version", "author", "homepage", "repository", "license", "keywords", "category", "tags",
)
# ENTRY_STRICT_FIELD：WorkBuddy 市场条目额外必需字段（CodeBuddy 官方市场写法，显式写出）
ENTRY_STRICT_FIELD = "strict"
# AUTHOR_REQUIRED_FIELDS：条目与清单 author 对象必需字段
AUTHOR_REQUIRED_FIELDS = ("name", "email")
# ENTRY_MATCHED_FIELDS：两份市场清单都登记的插件须逐项相等的条目字段
# （license / keywords 按宿主各自插件清单为准，不要求跨市场相等）
ENTRY_MATCHED_FIELDS = (
    "name", "source", "displayName", "displayName_i18n", "description", "description_i18n",
    "version", "author", "homepage", "repository", "category", "tags",
)
# FORBIDDEN_ROOT_DIRS：仓库根不得存在的范围外清单目录（适配范围仅 ZCode 与 WorkBuddy；仓库根只放市场清单）
FORBIDDEN_ROOT_DIRS = (".claude-plugin", ".codex-plugin")
# FORBIDDEN_PLUGIN_DIRS：插件目录内不得存在的范围外清单目录（插件清单只留 .zcode-plugin 与 .codebuddy-plugin）
FORBIDDEN_PLUGIN_DIRS = (".claude-plugin", ".codex-plugin")
# PLUGIN_SHARED_FIELDS：同一插件的两宿主插件清单必须相等的字段（WorkBuddy 清单由 ZCode 清单生成，两侧分别手改即漂移）
PLUGIN_SHARED_FIELDS = ("name", "version", "license", "keywords")


def _load_json_object(path: Path) -> tuple[dict | None, str]:
    """读取并解析 JSON 对象文件。

    Args:
        path: JSON 文件路径。
    Returns:
        (解析结果, 失败说明) 元组——文件缺失、JSON 非法或顶层不是对象时前者为 None、
        后者为中文失败说明；成功时失败说明为空字符串。
    """
    if not path.is_file():
        return None, f"文件缺失: {path.as_posix()}"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"JSON 读取失败 {path.as_posix()}: {type(exc).__name__}: {exc}"
    if not isinstance(payload, dict):
        return None, f"顶层不是 JSON 对象: {path.as_posix()}"
    return payload, ""


def discover_manifest_plugin_dirs(host: str) -> list[str]:
    """发现 plugins/ 下带指定宿主插件清单的插件目录名列表。

    Args:
        host: 宿主标识（zcode / workbuddy）。
    Returns:
        排序后的插件目录名列表（仅收录含同宿主 plugin.json 的普通目录）。
    """
    # manifest_rel：该宿主插件清单相对插件目录的路径
    manifest_rel = Path(PLUGIN_MANIFEST_DIRS[host]) / "plugin.json"
    return sorted(
        entry.name
        for entry in (REPO_ROOT / "plugins").iterdir()
        if entry.is_dir() and not entry.name.startswith(".") and (entry / manifest_rel).is_file()
    )


def _check_market_toplevel(host: str, payload: dict | None, load_error: str) -> CheckResult:
    """断言 (a)：单份市场清单文件存在且顶层字段齐全（owner 子字段、description_i18n 语言键、plugins 非空）。

    Args:
        host: 宿主标识。
        payload: 市场清单解析结果（不可用时为 None）。
        load_error: 清单加载失败说明（成功时为空字符串）。
    Returns:
        断言结果（失败详情指名缺失字段）。
    """
    label = f"清a-{host}顶层字段齐全"
    if payload is None:
        return CheckResult(label, False, load_error)
    # problems：违规明细（中文，逐项指名字段）
    problems = [f"顶层缺字段 {field}" for field in MARKET_TOP_FIELDS[host] if field not in payload]
    plugins_value = payload.get("plugins")
    if not isinstance(plugins_value, list) or not plugins_value:
        problems.append("plugins 必须是非空数组")
    owner = payload.get("owner")
    if not isinstance(owner, dict):
        problems.append("owner 必须是对象")
    else:
        problems.extend(f"owner 缺字段 {field}" for field in OWNER_REQUIRED_FIELDS[host] if field not in owner)
    i18n = payload.get("description_i18n")
    if host == "zcode" and not isinstance(i18n, dict):
        problems.append("description_i18n 必须是对象（含 en 与 zh-CN）")
    elif host == "zcode":
        problems.extend(f"description_i18n 缺语言键 {lang}" for lang in MARKET_I18N_LANGS if lang not in i18n)
    return CheckResult(label, not problems, "；".join(problems) or "顶层字段齐全")


def _check_market_entries(host: str, payload: dict | None, load_error: str) -> CheckResult:
    """断言 (b)：单份市场清单每个条目字段齐全且类型正确（WorkBuddy 条目另需 strict）。

    Args:
        host: 宿主标识。
        payload: 市场清单解析结果（不可用时为 None）。
        load_error: 清单加载失败说明。
    Returns:
        断言结果（失败详情逐条目指名字段）。
    """
    label = f"清b-{host}条目字段齐全"
    if payload is None:
        return CheckResult(label, False, load_error)
    entries = payload.get("plugins")
    if not isinstance(entries, list):
        return CheckResult(label, False, "plugins 不是数组，条目无从校验")
    # problems：违规明细（条目定位用 条目[i](name) 前缀）
    problems = []
    for index, entry in enumerate(entries):
        where = f"条目[{index}]({entry.get('name') if isinstance(entry, dict) else entry!r})"
        if not isinstance(entry, dict):
            problems.append(f"{where} 不是对象")
            continue
        problems.extend(f"{where} 缺字段 {field}" for field in ENTRY_REQUIRED_FIELDS if field not in entry)
        if host == "workbuddy" and entry.get(ENTRY_STRICT_FIELD) is not True:
            problems.append(f"{where} {ENTRY_STRICT_FIELD} 须显式为 true")
        if not isinstance(entry.get("source"), str):
            problems.append(f"{where} source 必须是字符串")
        keywords_value = entry.get("keywords")
        if not isinstance(keywords_value, list) or not keywords_value:
            problems.append(f"{where} keywords 必须是非空数组")
        tags_value = entry.get("tags")
        if not isinstance(tags_value, list) or not tags_value:
            problems.append(f"{where} tags 必须是非空字符串数组")
        elif not all(isinstance(tag, str) for tag in tags_value):
            problems.append(f"{where} tags 必须全为字符串")
        author = entry.get("author")
        if "author" in entry and not isinstance(author, dict):
            problems.append(f"{where} author 必须是对象")
        elif isinstance(author, dict):
            problems.extend(f"{where} author 缺字段 {field}" for field in AUTHOR_REQUIRED_FIELDS if field not in author)
    return CheckResult(label, not problems, "；".join(problems) or f"{len(entries)} 个条目字段齐全")


def _check_entry_set(host: str, payload: dict | None, load_error: str) -> CheckResult:
    """断言 (c)：市场条目 source 指向的插件目录集合与 plugins/ 下带同宿主清单的目录一一对应，条目 name 不重复。

    Args:
        host: 宿主标识。
        payload: 市场清单解析结果（不可用时为 None）。
        load_error: 清单加载失败说明。
    Returns:
        断言结果（失败详情指名多登、漏登与重名条目）。
    """
    label = f"清c-{host}条目集合准确"
    if payload is None:
        return CheckResult(label, False, load_error)
    entries = payload.get("plugins")
    if not isinstance(entries, list):
        return CheckResult(label, False, "plugins 不是数组，条目集合无从校验")
    # actual_names：清单登记的条目 name 列表；expected / actual_dirs：应登记目录与条目 source 解析出的目录集合
    # （本仓插件目录名 skill-forge 与插件名 aquilair-skill-forge 不同，集合以目录为键）
    actual_names = [entry.get("name") for entry in entries if isinstance(entry, dict)]
    expected = set(discover_manifest_plugin_dirs(host))
    actual_dirs = set()
    problems = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source = entry.get("source")
        if isinstance(source, str) and source.startswith("./plugins/"):
            actual_dirs.add(source[len("./plugins/"):])
        else:
            problems.append(f"条目({entry.get('name')}) source={source!r} 应为 './plugins/<目录名>' 形式")
    # duplicates：清单内重复出现的条目 name（排序保证报告稳定）
    duplicates = sorted({name for name in actual_names if actual_names.count(name) > 1})
    if duplicates:
        problems.append(f"条目 name 重复: {duplicates}")
    if expected - actual_dirs:
        problems.append(f"漏登记插件目录: {sorted(expected - actual_dirs)}")
    if actual_dirs - expected:
        problems.append(f"多登记目录: {sorted(actual_dirs - expected)}")
    return CheckResult(label, not problems, "；".join(problems) or f"条目集合与 {len(expected)} 个插件目录一致")

def _check_entry_vs_manifest(host: str, payload: dict | None, load_error: str) -> CheckResult:
    """断言 (d)：每个条目与同宿主插件清单逐字段一致（name / version / license / keywords / author）。

    条目 source 必须恰为 ./plugins/<目录名> 且该目录真实存在；条目 name 须等于插件清单 name
    （本仓插件目录名与插件名不同，不要求条目 name 等于目录名）。

    Args:
        host: 宿主标识。
        payload: 市场清单解析结果（不可用时为 None）。
        load_error: 清单加载失败说明。
    Returns:
        断言结果（失败详情指名条目、字段与两侧取值）。
    """
    label = f"清d-{host}条目与插件清单一致"
    if payload is None:
        return CheckResult(label, False, load_error)
    entries = payload.get("plugins")
    if not isinstance(entries, list):
        return CheckResult(label, False, "plugins 不是数组，条目无从比对")
    problems = []
    for entry in (item for item in entries if isinstance(item, dict)):
        # source / dir_name：条目 source 与其解析出的插件目录名（source 必须恰指向真实插件目录）
        source = entry.get("source")
        dir_name = source[len("./plugins/"):] if isinstance(source, str) and source.startswith("./plugins/") else None
        where = f"条目({entry.get('name')})"
        if not dir_name or not (REPO_ROOT / "plugins" / dir_name).is_dir():
            problems.append(f"{where} source={source!r} 应恰为 './plugins/<目录名>' 且目录真实存在")
            continue
        manifest, manifest_error = _load_json_object(
            REPO_ROOT / "plugins" / dir_name / PLUGIN_MANIFEST_DIRS[host] / "plugin.json"
        )
        if manifest is None:
            problems.append(f"{where} 插件清单不可用: {manifest_error}")
            continue
        for field in ("name", "version", "license", "keywords", "author"):
            if entry.get(field) != manifest.get(field):
                problems.append(f"{where} {field} 清单={manifest.get(field)!r} 条目={entry.get(field)!r} 不一致")
    return CheckResult(label, not problems, "；".join(problems) or f"{len(entries)} 个条目与插件清单一致")

def _check_cross_market(manifests: dict) -> CheckResult:
    """断言 (e)：两份市场清单顶层 name 相同，共有插件条目的展示字段逐项相等。

    Args:
        manifests: 各宿主市场清单解析结果（key 为宿主标识，不可用的宿主值为 None）。
    Returns:
        断言结果（失败详情指名清单、条目与字段）。
    """
    label = "清e-两份市场清单一致"
    payloads = {host: manifests.get(host) for host in MARKET_HOSTS}
    unusable = [host for host, payload in payloads.items() if payload is None]
    if unusable:
        return CheckResult(label, False, f"清单不可用: {unusable}")
    problems = []
    # names：两份清单顶层 name（必须相同）
    names = {host: payloads[host].get("name") for host in MARKET_HOSTS}
    if len(set(names.values())) != 1:
        problems.append(f"顶层 name 不一致: {names}")
    # workbuddy_entries：WorkBuddy 清单条目按 name 索引（只比对两份都登记的插件）
    workbuddy_entries = {
        entry.get("name"): entry
        for entry in payloads["workbuddy"].get("plugins", [])
        if isinstance(entry, dict)
    }
    for entry in payloads["zcode"].get("plugins", []):
        if not isinstance(entry, dict):
            continue
        counterpart = workbuddy_entries.get(entry.get("name"))
        if counterpart is None:
            continue
        problems.extend(
            f"插件 {entry.get('name')} 字段 {field} ZCode={entry.get(field)!r} WorkBuddy={counterpart.get(field)!r} 不一致"
            for field in ENTRY_MATCHED_FIELDS
            if entry.get(field) != counterpart.get(field)
        )
    return CheckResult(label, not problems, "；".join(problems) or "两份清单顶层与共有插件条目逐项一致")


def _check_no_foreign_dirs() -> CheckResult:
    """断言 (f)：范围外宿主的清单目录不存在（仓库根与插件目录两层都查）。

    Returns:
        断言结果（失败详情指名违规目录路径）。
    """
    label = "清f-范围外清单不存在"
    # leftovers：实际存在的范围外清单目录（仓库相对路径列表）
    leftovers = [name for name in FORBIDDEN_ROOT_DIRS if (REPO_ROOT / name).is_dir()]
    plugins_root = REPO_ROOT / "plugins"
    if plugins_root.is_dir():
        leftovers.extend(
            f"plugins/{entry.name}/{name}"
            for entry in sorted(plugins_root.iterdir())
            if entry.is_dir()
            for name in FORBIDDEN_PLUGIN_DIRS
            if (entry / name).is_dir()
        )
    return CheckResult(label, not leftovers, f"存在范围外清单目录: {leftovers}" if leftovers else "无范围外清单目录")


def _check_plugin_manifests_consistent() -> CheckResult:
    """断言 (g)：同一插件的两宿主插件清单关键字段相等（name / version / license / keywords）。

    WorkBuddy 插件清单由适配脚本从 ZCode 清单生成；两侧被分别手改时，只有这条断言能发现漂移。

    Returns:
        断言结果（失败详情指名插件、字段与两侧取值）。
    """
    label = "清g-两宿主插件清单一致"
    problems = []
    # shared_dirs：同时带两宿主插件清单的插件目录（只有这些插件才有两侧可比）
    shared_dirs = sorted(set(discover_manifest_plugin_dirs("zcode")) & set(discover_manifest_plugin_dirs("workbuddy")))
    for dir_name in shared_dirs:
        # manifests：该插件两宿主插件清单的解析结果（key 为宿主标识）
        manifests: dict[str, dict | None] = {}
        for host in MARKET_HOSTS:
            payload, load_error = _load_json_object(
                REPO_ROOT / "plugins" / dir_name / PLUGIN_MANIFEST_DIRS[host] / "plugin.json"
            )
            if payload is None:
                problems.append(f"plugins/{dir_name} {host} 插件清单不可用: {load_error}")
            manifests[host] = payload
        if any(payload is None for payload in manifests.values()):
            continue
        problems.extend(
            f"plugins/{dir_name} 字段 {field} zcode={manifests['zcode'].get(field)!r} "
            f"workbuddy={manifests['workbuddy'].get(field)!r} 不一致"
            for field in PLUGIN_SHARED_FIELDS
            if manifests["zcode"].get(field) != manifests["workbuddy"].get(field)
        )
    return CheckResult(label, not problems, "；".join(problems) or f"{len(shared_dirs)} 个插件两宿主清单关键字段逐项一致")


def check_marketplaces() -> list[CheckResult]:
    """对两份市场清单执行 (a)~(g) 全部断言并汇总结果。

    Returns:
        逐条断言结果列表——(a)~(d) 按宿主各一条、(e)(f)(g) 各一条；
        单条失败不阻断后续断言，依赖前置的断言如实记 FAIL。
    """
    # manifests / load_errors：各宿主市场清单解析结果与加载失败说明
    manifests: dict[str, dict | None] = {}
    load_errors: dict[str, str] = {}
    for host in MARKET_HOSTS:
        payload, load_error = _load_json_object(REPO_ROOT / MARKET_PATHS[host])
        manifests[host] = payload
        load_errors[host] = load_error
    return [
        _check_market_toplevel("zcode", manifests["zcode"], load_errors["zcode"]),
        _check_market_toplevel("workbuddy", manifests["workbuddy"], load_errors["workbuddy"]),
        _check_market_entries("zcode", manifests["zcode"], load_errors["zcode"]),
        _check_market_entries("workbuddy", manifests["workbuddy"], load_errors["workbuddy"]),
        _check_entry_set("zcode", manifests["zcode"], load_errors["zcode"]),
        _check_entry_set("workbuddy", manifests["workbuddy"], load_errors["workbuddy"]),
        _check_entry_vs_manifest("zcode", manifests["zcode"], load_errors["zcode"]),
        _check_entry_vs_manifest("workbuddy", manifests["workbuddy"], load_errors["workbuddy"]),
        _check_cross_market(manifests),
        _check_no_foreign_dirs(),
        _check_plugin_manifests_consistent(),
    ]


# ===========四、插件安装态巡检==========
# STATE_PLUGIN_DIR：被模拟安装的插件目录（仓库相对）——宿主只安装 plugins/<插件>/ 目录
STATE_PLUGIN_DIR = Path("plugins") / "skill-forge"


def check_plugin_state_lint() -> CheckResult:
    """把插件目录复制到系统临时目录，以插件根为仓库根跑巡检，断言安装态 0 ERROR。

    宿主只安装插件目录——巡检豁免清单等运行时资产必须在插件目录内有一份，否则安装态巡检
    会对元技能描述目标仓连接器的句子报 C9。全程在临时目录操作，不写仓库。

    Returns:
        断言结果——安装态巡检退出码为 0 即 PASS；副本构造失败或巡检非零退出记 FAIL 并附汇总行。
    """
    # label：断言标签（安装态系列）
    label = "装a-插件安装态巡检0ERROR"
    try:
        with tempfile.TemporaryDirectory(prefix="infra-plugin-state-") as tmp:
            # state_root：模拟宿主安装态的插件根目录（缓存目录与打包 zip 里只有插件目录本身）
            state_root = Path(tmp) / "skill-forge"
            shutil.copytree(
                REPO_ROOT / STATE_PLUGIN_DIR, state_root,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.zip"),
            )
            # proc：以插件根为仓库根执行巡检（巡检入口取脚本上级目录为仓库根）
            proc = subprocess.run(
                [sys.executable, "tools/lint_skills.py"], cwd=state_root,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            # summary：巡检汇总行（取报告里含「巡检汇总」的那一行）
            summary = [line for line in proc.stdout.splitlines() if "巡检汇总" in line]
            return CheckResult(label, proc.returncode == 0, summary[-1] if summary else (proc.stdout + proc.stderr)[-300:])
    except (OSError, subprocess.SubprocessError) as exc:
        return CheckResult(label, False, f"{type(exc).__name__}: {exc}")


# ===========五、报告与入口==========

def main() -> int:
    """对全部自动发现的技能执行断言并输出中文报告。

    Returns:
        进程退出码：全部 PASS/SKIP 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # failed：是否出现任一 FAIL 断言
    failed = False
    for skills_dir in SKILL_ROOTS:
        # skill_names：当前插件 skills 目录下自动发现的技能目录名列表
        skill_names = discover_skills(skills_dir)
        print(f"\n====插件 {skills_dir.parent.name}==== 发现 {len(skill_names)} 个技能: {skill_names}")
        for skill_name in skill_names:
            print(f"\n[{skill_name}]")
            for result in check_skill(skill_name, skills_dir):
                # status：断言状态字（None 为规格允许的跳过场景）
                status = "SKIP" if result.ok is None else ("PASS" if result.ok else "FAIL")
                print(f"  {result.label}: {status} ({result.detail})")
                failed = failed or result.ok is False
    # 市场清单校验：两份清单 (a)~(f) 断言并入同一报告流
    print("\n====市场清单====")
    for result in check_marketplaces():
        status = "SKIP" if result.ok is None else ("PASS" if result.ok else "FAIL")
        print(f"  {result.label}: {status} ({result.detail})")
        failed = failed or result.ok is False
    # 插件安装态巡检：宿主只安装插件目录，安装态巡检必须与仓库态同样 0 ERROR
    print("\n====插件安装态====")
    for result in [check_plugin_state_lint()]:
        status = "SKIP" if result.ok is None else ("PASS" if result.ok else "FAIL")
        print(f"  {result.label}: {status} ({result.detail})")
        failed = failed or result.ok is False
    print()
    if failed:
        print("====基础设施测试失败====")
        return 1
    print("====基础设施测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
