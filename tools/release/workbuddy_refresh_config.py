"""WorkBuddy 本机刷新链路的配置加载（三个刷新脚本共用）。

用途：为 refresh_aquilair / install_aquilair_workbuddy / install_aquilair_team 提供统一的
本机配置读取——用户目录 ~/.workbuddy/aquilair-tools/config.ini 放一份即生效；文件不存在、
无法解析、缺字段一律报错并指名，绝不静默用默认值。配置内容是机器特定值（本机工作区
路径、WorkBuddy 用户 id），不进任何仓库；样例见 tools/release/workbuddy-refresh.example.ini。

主要 Input：可选的配置文件路径（config_path，默认 RUNTIME_DIR / CONFIG_FILENAME）。
主要 Output：load_refresh_config 返回配置字典（workspace 工作区根目录、workbuddy_user_id
WorkBuddy 用户 id）；repo_root / experts_json 由配置推导源仓库根目录与 experts.json 位置。
配置有问题时抛 RefreshConfigError（中文消息，面向人工排查）。
"""

import configparser
from pathlib import Path

# WB：WorkBuddy 用户目录（按当前用户主目录推导，换机器不用改）
WB = Path.home() / ".workbuddy"
# RUNTIME_DIR：刷新链路的运行态目录——本机配置、安装前备份、装配暂存都放这里，不放仓库
RUNTIME_DIR = WB / "aquilair-tools"
# CONFIG_FILENAME：本机配置文件名（不入库）
CONFIG_FILENAME = "config.ini"
# EXAMPLE_FILENAME：仓库内的配置样例文件名（报错时指给用户照抄）
EXAMPLE_FILENAME = "workbuddy-refresh.example.ini"
# SECTION：配置文件里唯一的节名
SECTION = "local"
# REQUIRED_FIELDS：必填字段全集（出现其他键一律报错）
REQUIRED_FIELDS = ("workspace", "workbuddy_user_id")
# REPO_NAMES：三个源仓库的目录名（= 仓库名），都在本机配置的 workspace 下
REPO_NAMES = ("aquilair-ontology-forge", "aquilair-business-hub", "aquilair-skill-forge")


# ===========一、异常定义==========
class RefreshConfigError(Exception):
    """本机刷新配置不合法——消息为面向人工排查的中文，指名文件路径与原因。"""


# ===========二、配置加载与路径推导==========
def default_config_path() -> Path:
    """本机配置文件的默认位置。

    Returns:
        ~/.workbuddy/aquilair-tools/config.ini 的完整路径。
    """
    return RUNTIME_DIR / CONFIG_FILENAME


def load_refresh_config(config_path: Path | None = None) -> dict:
    """读取并校验本机刷新配置。

    Args:
        config_path: 配置文件路径；为 None 时取默认位置（default_config_path）。
    Returns:
        配置字典：workspace（Path，工作区根目录）、workbuddy_user_id（str，WorkBuddy 用户 id）。
    Raises:
        RefreshConfigError: 配置文件不存在、无法读取或解析、节或字段缺失、含未知键、
            workspace 不是已存在的目录。
    """
    #   1. 定位配置文件——不存在即报错，并指明样例文件
    path = config_path if config_path is not None else default_config_path()
    if not path.is_file():
        raise RefreshConfigError(
            f"找不到本机刷新配置 {path}——请参照技能工厂仓 tools/release/{EXAMPLE_FILENAME} 新建该文件"
        )
    #   2. 解析 INI（禁用插值：路径里的 % 不当占位符；utf-8-sig 兼容带 BOM 的文件）
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parsed = parser.read(path, encoding="utf-8-sig")
    except (configparser.Error, UnicodeDecodeError, OSError) as exc:
        raise RefreshConfigError(f"{path} 无法解析：{exc}") from exc
    if not parsed:
        raise RefreshConfigError(f"{path} 无法解析：文件为空")
    #   3. 节与字段校验——只认 SECTION 节；缺节、未知键、缺字段或空值一律指名
    if not parser.has_section(SECTION):
        raise RefreshConfigError(f"{path} 缺少节 [{SECTION}]")
    unknown = sorted(set(parser[SECTION]) - set(REQUIRED_FIELDS))
    if unknown:
        raise RefreshConfigError(
            f"{path} 的 [{SECTION}] 含未知键：{'、'.join(unknown)}（只认 {'、'.join(REQUIRED_FIELDS)}）"
        )
    missing = [field for field in REQUIRED_FIELDS if not parser[SECTION].get(field, "").strip()]
    if missing:
        raise RefreshConfigError(f"{path} 的 [{SECTION}] 缺少必填字段或字段为空：{'、'.join(missing)}")
    #   4. 取值并校验 workspace 是已存在的目录
    workspace = Path(parser[SECTION]["workspace"].strip()).expanduser()
    if not workspace.is_dir():
        raise RefreshConfigError(f"{path} 的 workspace 不是已存在的目录：{workspace}")
    return {"workspace": workspace, "workbuddy_user_id": parser[SECTION]["workbuddy_user_id"].strip()}


def repo_root(config: dict, repo_name: str) -> Path:
    """由配置推导某个源仓库的本地根目录。

    Args:
        config: load_refresh_config 返回的配置字典。
        repo_name: 仓库目录名（REPO_NAMES 之一）。
    Returns:
        <workspace>/<repo_name> 的完整路径。
    """
    return config["workspace"] / repo_name


def experts_json(config: dict) -> Path:
    """由配置推导 WorkBuddy 当前用户的 experts.json 位置。

    Args:
        config: load_refresh_config 返回的配置字典。
    Returns:
        ~/.workbuddy/experts/custom/<workbuddy_user_id>/experts.json 的完整路径。
    """
    return WB / "experts" / "custom" / config["workbuddy_user_id"] / "experts.json"


# ===========三、模块调试入口==========
if __name__ == "__main__":
    # loaded：默认位置的本机配置——人工观察「加载成功」或「拒绝并指名原因」两种输出
    try:
        loaded = load_refresh_config()
    except RefreshConfigError as exc:
        print(f"拒绝执行：{exc}")
    else:
        print(f"加载结果: workspace={loaded['workspace']} workbuddy_user_id={loaded['workbuddy_user_id']}")
