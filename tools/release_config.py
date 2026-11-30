"""仓库发布配置（release-publish.json）的加载与校验。

用途：为 push_record / release_record / release_publish 提供统一的仓库级发布配置读取——
目标仓库根放一份 release-publish.json 即启用；文件不存在视为未启用（正常分支，
返回 None），存在但内容有问题必须报错并指名，绝不静默当成未启用。
支持两种形态（按顶层键集合自动识别）：
  ① {"remotes": [...]}——仅启用远程一致性同步（历史形态，行为不变）；
  ② 完整形态——在 remotes 之外再配 label、两篇飞书文档地址、record/overview/install/
    artifacts/notify 全量对象，启用远程一致性 + 发版后自动同步飞书；所有键必填、
    不设默认值，出现未知键（顶层或对象内部）一律报错并指出键名与路径。
install 段支持两种安装包模式（互斥）：
  · 单包模式（默认）——package_name_template 与 install_step_prefix 必填；
  · 多包模式——配置可选键 packages（非空对象数组，每项只有 manifest 与
    package_name_template 两键，指向各安装包的清单与命名模板）；此时上述两个
    单包专属键必须缺席（否则报错指名），其余 install 键两模式同样必填。

主要 Input：目标仓库根目录路径（repo）、可选的配置文件路径（config_path，默认仓库根下 RELEASE_CONFIG_FILENAME）。
主要 Output：整个配置字典（保持配置顺序）或 None（未启用）；
配置有问题时抛 ReleaseConfigError（中文消息，面向人工排查）。
"""

import json
import subprocess
from pathlib import Path
from string import Formatter

# RELEASE_CONFIG_FILENAME：发布配置文件名——固定放在目标仓库根目录
RELEASE_CONFIG_FILENAME = "release-publish.json"

# TOP_LEVEL_KEYS：完整形态的合法顶层键全集（未知键一律报错）
TOP_LEVEL_KEYS = {"remotes", "label", "changelog_doc_url", "install_doc_url",
                  "record", "overview", "install", "artifacts", "notify"}
# OBJECT_KEYS：各配置对象内部的合法键全集（不含对象名自身）
OBJECT_KEYS = {
    "record": {"group_heading", "title_prefix"},
    "overview": {"table_header", "title_prefix", "row_label", "columns"},
    "install": {"table_header", "manifest_row_marker", "package_name_template",
                "columns", "profile_lead", "profile_body", "note_heading_prefix",
                "note_prefix", "note_template", "install_step_prefix",
                "current_state_prefix", "packages"},
    "notify": {"target_type", "target_id", "identity", "message_template"},
}
# INSTALL_OPTIONAL_KEYS：install 段的可选键（其余键按模式必填，见 _check_full_form）
INSTALL_OPTIONAL_KEYS = {"packages"}
# INSTALL_MULTI_FORBIDDEN：多包模式（配置 packages）下禁止出现的单包专属键
INSTALL_MULTI_FORBIDDEN = ("package_name_template", "install_step_prefix")
# PACKAGE_ITEM_KEYS：多包清单 packages 每项的合法键全集（两键齐全、无未知键）
PACKAGE_ITEM_KEYS = {"manifest", "package_name_template"}
# COLUMN_KEYS：overview 与 install 各自 columns 的合法键全集（三键齐全、非负整数、互不相同）
COLUMN_KEYS = {
    "overview": {"version", "date", "summary"},
    "install": {"package", "version", "content"},
}
# ARTIFACT_TYPE_KEYS：工件类型 → 该类型除 type 外允许的键集合（每项只能有本类型的键）
ARTIFACT_TYPE_KEYS = {
    "source_snapshot": set(),
    "diffstat": set(),
    "command": {"command", "manifest"},
}
# NOTIFY_PLACEHOLDERS：通知模板允许的占位符全集（九个，全局统一定义不得自行解释）
NOTIFY_PLACEHOLDERS = {"label", "title", "version", "version_number", "date",
                       "notes", "notes_plain", "changelog_doc_url", "install_doc_url"}
# IDEMPOTENCY_KEY_MAX_LEN：飞书幂等键长度上限（字符数，lark-cli 硬性限制）
IDEMPOTENCY_KEY_MAX_LEN = 50
# IDEMPOTENT_VERSION_RESERVE：幂等键长度预估时给版本段预留的字符数
#（按 v999.999.999 的保守上界 12 字符；配置校验阶段版本号未知，只能预留估算）
IDEMPOTENT_VERSION_RESERVE = 12


# ===========一、异常定义==========
class ReleaseConfigError(Exception):
    """发布配置不合法——消息为面向人工排查的中文，指名文件路径与原因。"""


# ===========二、Git 辅助封装==========
def _git(repo: Path, *args: str, check: bool = True) -> str:
    """在指定仓库执行 git 子命令并返回标准输出。

    Args:
        repo: 目标仓库根目录路径。
        *args: git 子命令及其参数。
        check: 为 False 时命令失败不抛异常，返回空串。
    Returns:
        去除首尾空白的标准输出；check=False 且失败时返回空串。
    Raises:
        subprocess.CalledProcessError: check=True 且命令返回非零时抛出。
    """
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, "git " + " ".join(args), result.stderr
        )
    return result.stdout.strip()


# ===========三、完整形态的结构校验==========
def _nonempty_str(value, where: str, path: Path) -> str:
    """校验单个字符串配置项：非空字符串且不含首尾空白。

    Args:
        value: 待校验的配置值。
        where: 配置项路径描述（如 install.profile_lead），用于报错指名。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的字符串原值。
    Raises:
        ReleaseConfigError: 不是字符串、为空或含首尾空白时抛出。
    """
    if not isinstance(value, str):
        raise ReleaseConfigError(f"{path} 的 {where} 必须是字符串（实为 {type(value).__name__}）")
    if not value or value != value.strip():
        raise ReleaseConfigError(f"{path} 的 {where} 必须是非空字符串且不含首尾空白（实为 {value!r}）")
    return value


def _check_object(raw: dict, obj_key: str, path: Path,
                  optional: frozenset = frozenset()) -> dict:
    """校验一个配置对象：必须为对象、必填键齐全、无未知键。

    Args:
        raw: 配置对象原始字典。
        obj_key: 对象名（record / overview / install / notify）。
        path: 配置文件路径（报错消息前缀）。
        optional: 允许缺席的键集合（install.packages 之类的可选键；
            仍受未知键白名单约束，缺席时不参与必填检查）。
    Returns:
        校验通过的对象字典。
    Raises:
        ReleaseConfigError: 不是对象、缺必填键或含未知键时抛出（指出键名与路径）。
    """
    where = obj_key  # 报错用的路径段（对象名）
    if not isinstance(raw, dict):
        raise ReleaseConfigError(f"{path} 的 {where} 必须是 JSON 对象（实为 {type(raw).__name__}）")
    missing = sorted(OBJECT_KEYS[obj_key] - optional - set(raw))
    if missing:
        raise ReleaseConfigError(f"{path} 的 {where} 缺少必填键：{'、'.join(missing)}")
    unknown = sorted(set(raw) - OBJECT_KEYS[obj_key])
    if unknown:
        raise ReleaseConfigError(
            f"{path} 的 {where} 存在未知的键：{'、'.join(unknown)}（允许的键: "
            f"{'、'.join(sorted(OBJECT_KEYS[obj_key]))}）")
    return raw


def _check_columns(columns, obj_key: str, path: Path) -> dict:
    """校验 columns 列号配置：三键齐全、非负整数、互不相同。

    Args:
        columns: columns 配置原始值。
        obj_key: 所属对象名（overview / install，决定合法键集合）。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的列号字典。
    Raises:
        ReleaseConfigError: 不是对象、缺键、未知键、负数、非整数或列号重复时抛出。
    """
    if not isinstance(columns, dict):
        raise ReleaseConfigError(f"{path} 的 {obj_key}.columns 必须是 JSON 对象（实为 {type(columns).__name__}）")
    if set(columns) != COLUMN_KEYS[obj_key]:
        raise ReleaseConfigError(
            f"{path} 的 {obj_key}.columns 键必须是 {'、'.join(sorted(COLUMN_KEYS[obj_key]))} 三键齐全"
            f"（实为 {'、'.join(sorted(columns)) or '（空）'}）")
    for col_key, col_value in columns.items():
        if not isinstance(col_value, int) or isinstance(col_value, bool) or col_value < 0:
            raise ReleaseConfigError(
                f"{path} 的 {obj_key}.columns.{col_key} 必须是非负整数（实为 {col_value!r}）")
    distinct = list(columns.values())
    if len(set(distinct)) != len(distinct):
        raise ReleaseConfigError(
            f"{path} 的 {obj_key}.columns 列号重复：{dict(sorted(columns.items()))}")
    return columns


def _check_packages(packages, path: Path) -> list:
    """校验 install.packages 多包清单：非空对象数组、每项两键齐全且模板含版本占位符。

    Args:
        packages: packages 配置原始值。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的多包清单列表（原样）。
    Raises:
        ReleaseConfigError: 不是非空数组、项不是对象、缺 manifest/package_name_template、
            含未知键、值为非法字符串或模板缺 {version_number} 时抛出。
    """
    if not isinstance(packages, list) or not packages:
        raise ReleaseConfigError(
            f"{path} 的 install.packages 必须是非空对象数组（实为 {type(packages).__name__}）")
    for index, item in enumerate(packages):
        where = f"install.packages[{index}]"  # 报错用的路径段（含数组下标）
        if not isinstance(item, dict):
            raise ReleaseConfigError(f"{path} 的 {where} 必须是 JSON 对象（实为 {type(item).__name__}）")
        missing = sorted(PACKAGE_ITEM_KEYS - set(item))
        if missing:
            raise ReleaseConfigError(f"{path} 的 {where} 缺少必填键：{'、'.join(missing)}")
        unknown = sorted(set(item) - PACKAGE_ITEM_KEYS)
        if unknown:
            raise ReleaseConfigError(
                f"{path} 的 {where} 存在不属于多包清单的键：{'、'.join(unknown)}"
                f"（允许的键: {'、'.join(sorted(PACKAGE_ITEM_KEYS))}）")
        _nonempty_str(item["manifest"], f"{where}.manifest", path)
        template = _nonempty_str(item["package_name_template"],
                                 f"{where}.package_name_template", path)
        if "{version_number}" not in template:
            raise ReleaseConfigError(
                f"{path} 的 {where}.package_name_template 必须含 {{version_number}}")
    return packages


def _check_artifacts(artifacts, path: Path) -> list:
    """校验 artifacts 工件清单：非空数组、每项只有本类型允许的键、类型数量与内容约束。

    Args:
        artifacts: artifacts 配置原始值。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的工件配置列表（原样）。
    Raises:
        ReleaseConfigError: 不是非空数组、项不是对象、type 缺失或未知、含其他类型的键、
            source_snapshot/diffstat/command 重复出现、command 缺 command/manifest、
            command 不是非空字符串数组或不恰好含一个 {out_dir}、manifest 空串时抛出。
    """
    if not isinstance(artifacts, list) or not artifacts:
        raise ReleaseConfigError(f"{path} 的 artifacts 必须是非空数组（实为 {type(artifacts).__name__}）")
    seen_types = []  # 已出现的工件类型（用于限制各类型至多一项）
    for index, item in enumerate(artifacts):
        where = f"artifacts[{index}]"  # 报错用的路径段（含数组下标）
        if not isinstance(item, dict):
            raise ReleaseConfigError(f"{path} 的 {where} 必须是 JSON 对象（实为 {type(item).__name__}）")
        artifact_type = item.get("type")  # 工件类型（source_snapshot / command / diffstat）
        if artifact_type not in ARTIFACT_TYPE_KEYS:
            raise ReleaseConfigError(
                f"{path} 的 {where}.type 必须是 {'、'.join(sorted(ARTIFACT_TYPE_KEYS))} 之一（实为 {artifact_type!r}）")
        allowed = {"type"} | ARTIFACT_TYPE_KEYS[artifact_type]
        unknown = sorted(set(item) - allowed)
        if unknown:
            raise ReleaseConfigError(
                f"{path} 的 {where}（类型 {artifact_type}）存在不属于自己的键：{'、'.join(unknown)}")
        seen_types.append(artifact_type)
        if artifact_type == "command":
            command = item.get("command")  # 打包命令数组（{python} 与 {out_dir} 占位符）
            if not isinstance(command, list) or not command or not all(
                    isinstance(part, str) and part for part in command):
                raise ReleaseConfigError(
                    f"{path} 的 {where}.command 必须是非空字符串数组（实为 {command!r}）")
            if command.count("{out_dir}") != 1:
                raise ReleaseConfigError(
                    f"{path} 的 {where}.command 必须恰好有一项等于 {{out_dir}}（实为 {command!r}）")
            _nonempty_str(item.get("manifest"), f"{where}.manifest", path)
    for artifact_type, allowed_count in (("source_snapshot", 1), ("diffstat", 1), ("command", 1)):
        if seen_types.count(artifact_type) > allowed_count:
            raise ReleaseConfigError(f"{path} 的 artifacts 里 {artifact_type} 类型至多一项")
    return artifacts


def _check_notify(notify: dict, label: str, path: Path) -> dict:
    """校验 notify 通知配置：目标类型、目标 id 与消息模板占位符约束。

    Args:
        notify: notify 配置对象（已过 _check_object 结构校验）。
        label: 已校验通过的 label（幂等键长度预估用）。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        校验通过的 notify 字典。
    Raises:
        ReleaseConfigError: target_type 或 identity 非法、message_template 缺必需占位符、
            含白名单外占位符或预估幂等键超长时抛出。
    """
    target_type = notify["target_type"]  # 通知目标类型（chat 群聊 / user 个人）
    if target_type not in ("chat", "user"):
        raise ReleaseConfigError(f"{path} 的 notify.target_type 只能是 chat 或 user（实为 {target_type!r}）")
    identity = notify["identity"]  # 发送身份（user 用户 / bot 机器人）
    if identity not in ("user", "bot"):
        raise ReleaseConfigError(f"{path} 的 notify.identity 只能是 user 或 bot（实为 {identity!r}）")
    _nonempty_str(notify["target_id"], "notify.target_id", path)
    template = _nonempty_str(notify["message_template"], "notify.message_template", path)
    #   占位符解析：Formatter 提取全部字段名（{{}} 转义不算字段），必须 ⊆ 九个白名单占位符
    fields = {name for _, name, _, _ in Formatter().parse(template) if name}
    illegal = sorted(fields - NOTIFY_PLACEHOLDERS)
    if illegal:
        raise ReleaseConfigError(
            f"{path} 的 notify.message_template 含不允许的占位符：{'、'.join(illegal)}"
            f"（允许: {'、'.join(sorted(NOTIFY_PLACEHOLDERS))}）")
    required = {"title", "changelog_doc_url"}
    missing = sorted(required - fields)
    if missing:
        raise ReleaseConfigError(f"{path} 的 notify.message_template 缺少必需占位符：{'、'.join(missing)}")
    #   幂等键 = {label}-{version}，配置校验阶段版本未知，按保守版本长度预留估算
    estimated = len(label) + 1 + IDEMPOTENT_VERSION_RESERVE  # 预估幂等键长度（字符数）
    if estimated > IDEMPOTENCY_KEY_MAX_LEN:
        raise ReleaseConfigError(
            f"{path} 的 label 过长：按 {{label}}-{{version}} 生成幂等键预估 {estimated} 字符，"
            f"超过上限 {IDEMPOTENCY_KEY_MAX_LEN}（请缩短 label）")
    return notify


def _check_full_form(raw: dict, path: Path) -> None:
    """对完整形态配置做全量结构校验（remotes 已在上游校验过，这里校验其余全部键）。

    Args:
        raw: 整个配置字典（顶层键多于 {remotes} 的形态）。
        path: 配置文件路径（报错消息前缀）。
    Returns:
        None（全部通过时静默；任何问题抛 ReleaseConfigError）。
    Raises:
        ReleaseConfigError: 缺必填键、字符串项非法、模板占位符不符、列号非法、
            工件清单非法或通知配置非法时抛出。
    """
    missing = sorted(TOP_LEVEL_KEYS - {"remotes"} - set(raw))
    if missing:
        raise ReleaseConfigError(f"{path} 缺少必填键：{'、'.join(missing)}（完整形态所有键必填）")
    label = _nonempty_str(raw["label"], "label", path)
    for url_key in ("changelog_doc_url", "install_doc_url"):  # 两篇飞书文档地址
        url = _nonempty_str(raw[url_key], url_key, path)
        if not url.startswith("https://"):
            raise ReleaseConfigError(f"{path} 的 {url_key} 必须以 https:// 开头（实为 {url!r}）")
    for obj_key in OBJECT_KEYS:  # record / overview / install / notify 四对象结构校验
        #   install 的模式专属键（可选 packages + 单包专属两键）不参与通用必填检查，
        #   由下方按模式的分支显式校验（多包禁止 / 单包必填）
        optional = INSTALL_OPTIONAL_KEYS | set(INSTALL_MULTI_FORBIDDEN) \
            if obj_key == "install" else frozenset()
        _check_object(raw[obj_key], obj_key, path, optional=optional)
    record = raw["record"]
    _nonempty_str(record["group_heading"], "record.group_heading", path)
    _nonempty_str(record["title_prefix"], "record.title_prefix", path)
    overview = raw["overview"]
    _nonempty_str(overview["table_header"], "overview.table_header", path)
    _nonempty_str(overview["title_prefix"], "overview.title_prefix", path)
    _nonempty_str(overview["row_label"], "overview.row_label", path)
    _check_columns(overview["columns"], "overview", path)
    install = raw["install"]
    #   两模式共有的必填字符串键（note_* 含 note_heading_prefix / note_prefix / note_template）
    for str_key in ("table_header", "manifest_row_marker", "profile_lead", "profile_body",
                    "note_heading_prefix", "note_prefix", "note_template",
                    "current_state_prefix"):
        _nonempty_str(install[str_key], f"install.{str_key}", path)
    if "packages" in install:
        #   多包模式：单包专属键禁止出现，包清单逐项校验
        forbidden = sorted(set(INSTALL_MULTI_FORBIDDEN) & set(install))
        if forbidden:
            raise ReleaseConfigError(
                f"{path} 的 install 配置了 packages（多包模式），"
                f"单包专属键不得再出现：{'、'.join(forbidden)}")
        _check_packages(install["packages"], path)
    else:
        #   单包模式：包名模板与安装步骤前缀必填，模板须含版本占位符
        missing_solo = sorted(set(INSTALL_MULTI_FORBIDDEN) - set(install))
        if missing_solo:
            raise ReleaseConfigError(f"{path} 的 install 缺少必填键：{'、'.join(missing_solo)}")
        for str_key in ("package_name_template", "install_step_prefix"):
            _nonempty_str(install[str_key], f"install.{str_key}", path)
        if "{version_number}" not in install["package_name_template"]:
            raise ReleaseConfigError(f"{path} 的 install.package_name_template 必须含 {{version_number}}")
    _check_columns(install["columns"], "install", path)
    #   note_template 必须含 {notes}；{version} 可选（部分仓的更新说明段不带版本号）；
    #   除这两个占位符外不得有其他花括号
    note_template = install["note_template"]
    if "{notes}" not in note_template:
        raise ReleaseConfigError(f"{path} 的 install.note_template 必须含 {{notes}}")
    rest = note_template.replace("{version}", "").replace("{notes}", "")
    if "{" in rest or "}" in rest:
        raise ReleaseConfigError(
            f"{path} 的 install.note_template 除 {{version}} 与 {{notes}} 外不得有其他花括号")
    _check_artifacts(raw["artifacts"], path)
    _check_notify(raw["notify"], label, path)


# ===========四、配置加载==========
def load_release_config(repo: Path, config_path: Path | None = None) -> dict | None:
    """加载并校验目标仓库的发布配置。

    Args:
        repo: 目标仓库根目录路径（校验远程名与上游远程时使用）。
        config_path: 显式指定配置文件路径；缺省用仓库根下 RELEASE_CONFIG_FILENAME。
    Returns:
        整个配置字典（保持配置顺序）：完整形态返回全部键；仅 {"remotes": [...]} 的
        历史形态原样返回（仅启用远程一致性）；配置文件不存在返回 None（未启用）。
    Raises:
        ReleaseConfigError: 配置存在但不是合法 JSON、顶层不是对象、含未知顶层键、
            remotes 缺失/类型不对/为空/有重复/有空白或非字符串项、远程名不存在、
            遗漏上游远程、当前分支无上游跟踪；完整形态缺键、对象内部键非法、
            模板占位符不符、列号非法、工件清单非法或通知配置非法。
    """
    #   1. 定位配置文件；不存在 = 未启用（正常分支，明示一句日志后返回 None）
    path = config_path if config_path is not None else repo / RELEASE_CONFIG_FILENAME
    if not path.exists():
        print(f"====未启用====: {repo.name} 仓库根无 {RELEASE_CONFIG_FILENAME}，远程一致性同步未启用")
        return None
    #   2. 读取 JSON——存在但读不了/解析不了必须报错，不得当成未启用
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ReleaseConfigError(f"{path} 不是合法 JSON：{exc}") from exc
    except OSError as exc:
        raise ReleaseConfigError(f"{path} 无法读取：{exc}") from exc
    if not isinstance(raw, dict):
        raise ReleaseConfigError(f"{path} 顶层必须是 JSON 对象（实为 {type(raw).__name__}）")
    #   3. 顶层键白名单——未知键一律报错指名（不论历史形态还是完整形态）
    unknown = sorted(set(raw) - TOP_LEVEL_KEYS)
    if unknown:
        raise ReleaseConfigError(
            f"{path} 存在未知的顶层键：{'、'.join(unknown)}"
            f"（允许的键: {'、'.join(sorted(TOP_LEVEL_KEYS))}）")
    if "remotes" not in raw:
        raise ReleaseConfigError(f"{path} 缺少 remotes 配置（须列出全部需要同步的远程名）")
    #   4. remotes 结构校验：非空字符串数组、无重复、无空白项
    remotes = raw["remotes"]  # 配置的远程名列表（须覆盖上游与全部镜像）
    if not isinstance(remotes, list):
        raise ReleaseConfigError(
            f"{path} 的 remotes 必须是非空字符串数组（实为 {type(remotes).__name__}）")
    if not remotes:
        raise ReleaseConfigError(f"{path} 的 remotes 是空数组——至少要包含上游远程")
    seen: set = set()
    for item in remotes:
        if not isinstance(item, str):
            raise ReleaseConfigError(f"{path} 的 remotes 含非字符串项：{item!r}")
        if not item.strip():
            raise ReleaseConfigError(f"{path} 的 remotes 含空白远程名：{item!r}")
        if item in seen:
            raise ReleaseConfigError(f"{path} 的 remotes 存在重复项：{item}")
        seen.add(item)
    #   5. 远程名必须真实存在于 git（臆造的远程名在推送时必然失败，提前拦下）
    git_remotes = _git(repo, "remote").split()
    missing = [r for r in remotes if r not in git_remotes]
    if missing:
        raise ReleaseConfigError(
            f"{path} 的 remotes 含不存在的远程：{'、'.join(missing)}"
            f"（git 已配置远程: {' '.join(git_remotes) or '（无）'}）")
    #   6. 上游远程必须在 remotes 中——上游漏配会让主推送脱离一致性校验
    upstream_ref = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
                        "@{u}", check=False)
    if not upstream_ref:
        raise ReleaseConfigError(
            f"{path} 校验失败：当前分支无上游跟踪（先 git push -u <远程> <分支> 建立跟踪再启用）")
    upstream = upstream_ref.split("/", 1)[0]  # @{u} 形如 gitlab/master，取斜杠前段
    if upstream not in remotes:
        raise ReleaseConfigError(
            f"{path} 配置遗漏上游远程：{upstream}（remotes 必须包含分支上游远程）")
    #   7. 形态识别：顶层恰为 {remotes} = 历史形态（仅远程一致性，行为不变）；
    #      含任一飞书发布键 = 完整形态，必须九键齐全并做全量结构校验
    if set(raw) == {"remotes"}:
        return {"remotes": list(remotes)}
    _check_full_form(raw, path)
    return raw


# ===========四、模块调试入口==========
if __name__ == "__main__":
    # demo_repo：用当前目录作为演示仓库，人工观察配置加载输出
    demo_repo = Path(".").resolve()
    print(f"加载结果: {load_release_config(demo_repo)}")
