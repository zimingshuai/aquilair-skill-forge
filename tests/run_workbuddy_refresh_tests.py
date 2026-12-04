"""本机刷新链路测试：WorkBuddy 刷新配置加载与三个刷新脚本的隔离端到端行为。

主要 Input：tools/release/workbuddy_refresh_config.py（函数级导入）；tools/release/ 下
refresh_aquilair.py / install_aquilair_workbuddy.py / install_aquilair_team.py（子进程运行）；
系统临时目录里的伪用户目录（子进程 USERPROFILE 重定向）与临时工作区夹具
（三个 git init 仓库 + 六个最小合规专家包 + 三份宿主登记文件）。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====本机刷新链路测试通过/失败==== 定界）；
进程退出码全过为 0、任一 FAIL 为 1。子进程读写的用户目录全部落在临时伪用户目录里，
测试全程不读写真实的 ~/.workbuddy 下任何文件（对仓库目录 tools/release/ 只读）。
"""

import configparser
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import namedtuple
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入导入路径以引用被测模块
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tools.release.workbuddy_refresh_config import (
    EXAMPLE_FILENAME, REPO_NAMES, RefreshConfigError, default_config_path,
    experts_json, load_refresh_config, repo_root,
)

# 三个被测脚本路径（子进程运行对象）
REFRESH_SCRIPT = REPO_ROOT / "tools" / "release" / "refresh_aquilair.py"
INSTALL_WORKBUDDY = REPO_ROOT / "tools" / "release" / "install_aquilair_workbuddy.py"
INSTALL_TEAM = REPO_ROOT / "tools" / "release" / "install_aquilair_team.py"

# 四个业务专家包：hub 仓 plugins/ 下的自包含包目录名
HUB_PACKAGE_NAMES = (
    "fnb-inventory-analyst", "mfg-transfer-planner", "launch-poc-advisor", "xgimi-supply-demand-balancer",
)
# 两个单专家包：本体仓与技能工厂仓 plugins/ 下的包目录名
SINGLE_PACKAGE_NAMES = ("aquilair-ontology-forge", "aquilair-skill-forge")

# GATE_STUB：夹具里 hub 仓口径闸门的替身——真实闸门巡检的是 hub 仓真实专家包的人设与技能文件，
# 夹具里没有这些内容；恒通过的替身只为让团队安装脚本的校验链走通（刷新链路的断言不依赖它）
GATE_STUB = '"""夹具闸门替身：恒通过。"""\nimport sys\n\nsys.exit(0)\n'
# FORGE_CHANNEL_KEY：业务锻造师技能通道的安装登记键（首次刷新场景下尚不存在的那个）
FORGE_CHANNEL_KEY = "aquilair-skill-forge@aquilair-forge"


# ===========一、测试环境搭建==========
def _run_script(fake_home: Path, script: Path, *args: str) -> tuple:
    """以子进程运行被测脚本（cwd=仓库根，USERPROFILE 重定向到伪用户目录）。

    Args:
        fake_home: 伪用户目录（子进程 USERPROFILE，Windows 上 Path.home() 随之指向这里）。
        script: 被测脚本路径。
        *args: 附加命令行参数。
    Returns:
        (退出码, stdout + "\n" + stderr 合并文本)。
    """
    # PYTHONIOENCODING：stdio 用 utf-8 防 Windows 控制台乱码；PYTHONDONTWRITEBYTECODE：不写 __pycache__
    env = dict(os.environ, USERPROFILE=str(fake_home), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, str(script), *args], cwd=str(REPO_ROOT),
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=env, timeout=120)
    return result.returncode, result.stdout + "\n" + result.stderr


def _expect_reject(check, tag: str, path: Path, keywords: tuple) -> None:
    """断言按显式路径加载配置被拒绝：抛 RefreshConfigError 且消息逐个含各关键字。

    Args:
        check: 断言上报回调。
        tag: 场景名（进断言名，便于失败定位）。
        path: 配置文件路径（内容已由调用方写好，或本就不存在）。
        keywords: 消息必须逐个包含的关键字。
    """
    try:
        result = load_refresh_config(config_path=path)
        check(f"{tag}：抛 RefreshConfigError", False, f"未抛异常，返回 {result}")
    except RefreshConfigError as exc:
        message = str(exc)
        check(f"{tag}：抛 RefreshConfigError", True, "")
        for keyword in keywords:
            check(f"{tag}：消息含「{keyword}」", keyword in message, message[-300:])


def make_plugin(repo_dir: Path, name: str) -> None:
    """在仓库的 plugins/ 下写一个最小合规专家包（结构对齐安装脚本的校验规范）。

    Args:
        repo_dir: 该包所在仓库的根目录。
        name: 包名（同时是目录名与 agentName）。
    """
    root = repo_dir / "plugins" / name  # root：包根目录
    manifest = {
        "name": name,
        "version": "1.0.0",
        "description": "测试专家包",
        "expertType": "agent",
        "agentName": name,
        "displayName": f"{name} 显示名",
        "profession": "测试专家",
        "avatar": "assets/avatar.png",
        "quickPrompts": ["提示一", "提示二", "提示三"],  # quickPrompts：规范要求恰 3 条字符串
        "skills": ["demo-skill"],
        "agents": [f"agents/{name}.md"],
    }
    (root / ".codebuddy-plugin").mkdir(parents=True)
    (root / ".codebuddy-plugin" / "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    (root / "assets").mkdir()
    (root / "assets" / "avatar.png").write_bytes(b"png-bytes-for-test-0123456789abcdef")  # 几十字节的非空头像
    (root / "demo-skill").mkdir()
    (root / "demo-skill" / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: 演示技能\n---\n\n正文\n", encoding="utf-8", newline="\n")
    (root / "agents").mkdir()
    (root / "agents" / f"{name}.md").write_text(
        f"---\nname: {name}\ndisplayName: {name} 显示名\nprofession: 测试专家\nmaxTurns: 5\n---\n\n正文\n",
        encoding="utf-8", newline="\n")


# E2eEnv：端到端用例的隔离环境——base 临时根、fake_home 伪用户目录、ws 临时工作区、
# ontology_repo / hub_repo / forge_repo 三个夹具仓库、config_path 本机配置文件路径
E2eEnv = namedtuple("E2eEnv", "base fake_home ws ontology_repo hub_repo forge_repo config_path")


def _make_e2e_env(base: Path) -> E2eEnv:
    """在临时目录组装端到端环境：伪用户目录、三仓夹具、六个专家包、三份登记与本机配置。

    Args:
        base: 环境根目录（已存在）。
    Returns:
        组装好的 E2eEnv。
    """
    fake_home = base / "fake-home"  # fake_home：伪用户目录（子进程 USERPROFILE 指向这里）
    ws = base / "ws"  # ws：临时工作区（本机配置的 workspace 字段指向它）
    ontology_repo = ws / "aquilair-ontology-forge"
    hub_repo = ws / "aquilair-business-hub"
    forge_repo = ws / "aquilair-skill-forge"
    #   1. 三个夹具仓库 git init（--install-hooks 需要 .git/hooks 存在，不需要提交）
    for repo in (ontology_repo, hub_repo, forge_repo):
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, check=True)
    #   2. 六个最小合规专家包：本体仓 1 个、技能工厂仓 1 个、hub 仓 4 个业务包
    for repo, names in ((ontology_repo, ["aquilair-ontology-forge"]),
                        (forge_repo, ["aquilair-skill-forge"]),
                        (hub_repo, list(HUB_PACKAGE_NAMES))):
        for name in names:
            make_plugin(repo, name)
    #   3. 伪用户目录预置三份登记文件（WorkBuddy 宿主侧的既有形态）
    my_experts = fake_home / ".workbuddy" / "plugins" / "marketplaces" / "my-experts"
    (my_experts / ".codebuddy-plugin").mkdir(parents=True)
    (my_experts / ".codebuddy-plugin" / "marketplace.json").write_text('{"plugins": []}', encoding="utf-8")
    experts_dir = fake_home / ".workbuddy" / "experts" / "custom" / "test-user-id"
    experts_dir.mkdir(parents=True)
    (experts_dir / "experts.json").write_text("[]", encoding="utf-8")
    # forge 预置安装登记：forge 包的技能通道是 aquilair-forge（--check 对它的既有要求，非测试特判）
    forge_cache = fake_home / ".workbuddy" / "plugins" / "cache" / "aquilair-forge" / "aquilair-skill-forge" / "1.0.0"
    installed = {
        "plugins": {
            "aquilair-skill-forge@aquilair-forge": [
                {"scope": "user", "installPath": str(forge_cache), "version": "1.0.0"}
            ]
        }
    }
    (fake_home / ".workbuddy" / "plugins" / "installed_plugins.json").write_text(
        json.dumps(installed, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    #   4. 本机配置：workspace 指向临时工作区（正斜杠形式）、用户 id 指向预置的 test-user-id
    config_path = fake_home / ".workbuddy" / "aquilair-tools" / "config.ini"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        f"[local]\nworkspace = {ws.as_posix()}\nworkbuddy_user_id = test-user-id\n",
        encoding="utf-8", newline="\n")
    return E2eEnv(base, fake_home, ws, ontology_repo, hub_repo, forge_repo, config_path)


def _hook_var(hook_text: str, name: str) -> str:
    """从钩子脚本文本里取 VAR="..." 形式变量的值。

    Args:
        hook_text: 钩子文件全文。
        name: 变量名（如 REFRESH / PY）。
    Returns:
        引号内的值；找不到该行时返回空串。
    """
    prefix = f'{name}="'  # prefix：形如 REFRESH=" 的行首
    for line in hook_text.splitlines():
        if line.startswith(prefix) and line.endswith('"'):
            return line[len(prefix):-1]
    return ""


# ===========二、用例==========
def case_t1(check) -> None:
    """T1 配置加载：坏配置逐类拒绝且消息指名原因，合法配置与仓库样例正确解析。"""
    with tempfile.TemporaryDirectory(prefix="wb-refresh-t1-") as tmp:
        base = Path(tmp)  # base：本用例临时目录——各场景配置写在这里，workspace 字段指向它

        #   a. 文件不存在：消息含该路径与样例文件名
        missing = base / "absent.ini"
        _expect_reject(check, "a 文件不存在", missing, (str(missing), EXAMPLE_FILENAME))

        #   b. 内容只有一行且没有节头：INI 解析直接失败
        path_b = base / "no-section.ini"
        path_b.write_text("workspace = x\n", encoding="utf-8", newline="\n")
        _expect_reject(check, "b 无节头", path_b, ("无法解析",))

        #   c. 节名写成 [other]（两字段齐全）：缺 [local] 节拒绝
        path_c = base / "other-section.ini"
        path_c.write_text(f"[other]\nworkspace = {base}\nworkbuddy_user_id = uid-c\n",
                          encoding="utf-8", newline="\n")
        _expect_reject(check, "c 节名不是 local", path_c, ("缺少节 [local]",))

        #   d. 节 [local] 只有 workspace、缺 workbuddy_user_id（workspace 指向已存在的临时目录）
        path_d = base / "missing-field.ini"
        path_d.write_text(f"[local]\nworkspace = {base}\n", encoding="utf-8", newline="\n")
        _expect_reject(check, "d 缺 workbuddy_user_id", path_d, ("workbuddy_user_id",))

        #   e. workbuddy_user_id 有键但值为空
        path_e = base / "empty-field.ini"
        path_e.write_text(f"[local]\nworkspace = {base}\nworkbuddy_user_id = \n",
                          encoding="utf-8", newline="\n")
        _expect_reject(check, "e workbuddy_user_id 空值", path_e, ("workbuddy_user_id",))

        #   f. 两字段之外多出一个键 foo
        path_f = base / "unknown-key.ini"
        path_f.write_text(f"[local]\nworkspace = {base}\nworkbuddy_user_id = uid-f\nfoo = bar\n",
                          encoding="utf-8", newline="\n")
        _expect_reject(check, "f 未知键 foo", path_f, ("foo",))

        #   g. workspace 指向不存在的目录
        path_g = base / "bad-workspace.ini"
        path_g.write_text(f"[local]\nworkspace = {base / 'gone'}\nworkbuddy_user_id = uid-g\n",
                          encoding="utf-8", newline="\n")
        _expect_reject(check, "g workspace 目录不存在", path_g, ("不是已存在的目录",))

        #   h. 合法文件：带 # 注释行、两个值的两侧各带一个空格、workspace 用正斜杠形式
        path_h = base / "valid.ini"
        path_h.write_text(
            f"# 注释行\n[local]\nworkspace = {base.as_posix()}\nworkbuddy_user_id = uid-h \n",
            encoding="utf-8", newline="\n")
        loaded = load_refresh_config(config_path=path_h)
        check("h 返回 dict", isinstance(loaded, dict), f"{type(loaded)}")
        check("h workspace 等于临时目录的 Path", loaded.get("workspace") == base, f"{loaded.get('workspace')}")
        check("h workbuddy_user_id 等于去掉首尾空白的值",
              loaded.get("workbuddy_user_id") == "uid-h", f"{loaded.get('workbuddy_user_id')}")

        #   i. 仓库内样例文件：可解析、[local] 键集合恰为两键、两个值都非空
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(REPO_ROOT / "tools" / "release" / EXAMPLE_FILENAME, encoding="utf-8")
        check("i 样例可解析且含 [local] 节", parser.has_section("local"), "")
        check("i 键集合恰为 {workspace, workbuddy_user_id}",
              set(parser["local"]) == {"workspace", "workbuddy_user_id"}, f"{sorted(parser['local'])}")
        check("i 两个值都非空",
              all(parser["local"].get(k, "").strip() for k in ("workspace", "workbuddy_user_id")), "")


def case_t2(check) -> None:
    """T2 路径推导：默认配置路径、配置驱动的仓库根目录与 experts.json 位置、仓库名清单。"""
    config = {"workspace": Path("D:/ws"), "workbuddy_user_id": "uid-1"}  # config：固定配置值（函数级，不落盘）
    check("default_config_path 等于 ~/.workbuddy/aquilair-tools/config.ini",
          default_config_path() == Path.home() / ".workbuddy" / "aquilair-tools" / "config.ini",
          f"{default_config_path()}")
    for name in REPO_NAMES:
        check(f"repo_root({name}) 等于 workspace 下的同名目录",
              repo_root(config, name) == Path("D:/ws") / name, f"{repo_root(config, name)}")
    check("experts_json 等于 ~/.workbuddy/experts/custom/uid-1/experts.json",
          experts_json(config) == Path.home() / ".workbuddy" / "experts" / "custom" / "uid-1" / "experts.json",
          f"{experts_json(config)}")
    check("REPO_NAMES 恰为三个源仓库名",
          REPO_NAMES == ("aquilair-ontology-forge", "aquilair-business-hub", "aquilair-skill-forge"),
          f"{REPO_NAMES}")


def case_t3(check) -> None:
    """T3 缺配置即拒绝：三个脚本在无配置的伪用户目录下全部拒绝且无任何写入。"""
    with tempfile.TemporaryDirectory(prefix="wb-refresh-t3-") as tmp:
        fake_home = Path(tmp)  # fake_home：伪用户目录——不放配置文件，脚本必须在任何写入前拒绝
        for script, argv in (
            (REFRESH_SCRIPT, ("--status",)),
            (INSTALL_WORKBUDDY, ("--dry-run",)),
            (INSTALL_TEAM, ("--dry-run",)),
        ):
            code, out = _run_script(fake_home, script, *argv)
            check(f"{script.name} 退出码非 0", code != 0, f"退出码={code}\n{out[-300:]}")
            check(f"{script.name} 输出含「拒绝执行」且含「config.ini」",
                  "拒绝执行" in out and "config.ini" in out, out[-300:])
            check(f"{script.name} 输出不含 Traceback", "Traceback" not in out, out[-200:])
            check(f"{script.name} 运行后伪用户目录下不存在 .workbuddy 目录",
                  not (fake_home / ".workbuddy").exists(), "")


def case_t4(check) -> None:
    """T4 隔离环境端到端：安装、装配计划、状态对比、钩子安装全部落在伪用户目录与夹具仓库。"""
    with tempfile.TemporaryDirectory(prefix="wb-refresh-t4-") as tmp:
        env = _make_e2e_env(Path(tmp))
        fake_home = env.fake_home
        wb = fake_home / ".workbuddy"  # wb：伪用户目录下的 WorkBuddy 宿主目录
        runtime = wb / "aquilair-tools"  # runtime：刷新链路的本机运行态目录（备份与暂存应落这里）

        #   4a. 单专家安装（无参写模式）：装配、登记、备份、暂存全部就位且不写仓库
        code, out = _run_script(fake_home, INSTALL_WORKBUDDY)
        check("4a 退出码为 0", code == 0, f"退出码={code}\n{out[-800:]}")
        for name in SINGLE_PACKAGE_NAMES:
            check(f"4a 卡片副本清单存在 {name}",
                  (wb / "plugins" / "marketplaces" / "my-experts" / "plugins" / name
                   / ".codebuddy-plugin" / "plugin.json").is_file(), "")
            check(f"4a 运行时副本清单存在 {name}",
                  (wb / "plugins" / "cache" / "my-experts" / name / "1.0.0"
                   / ".codebuddy-plugin" / "plugin.json").is_file(), "")
        market = json.loads((wb / "plugins" / "marketplaces" / "my-experts" / ".codebuddy-plugin"
                             / "marketplace.json").read_text(encoding="utf-8"))
        entries = market.get("plugins", [])
        check("4a marketplace.json 的 plugins 恰两个条目", len(entries) == 2,
              f"{[e.get('name') for e in entries]}")
        check("4a marketplace.json 的 name 集合等于两个包名",
              {e.get("name") for e in entries} == set(SINGLE_PACKAGE_NAMES),
              f"{sorted(str(e.get('name')) for e in entries)}")
        check("4a marketplace.json 两个条目的 version 都是 1.0.0",
              all(e.get("version") == "1.0.0" for e in entries), "")
        ids = json.loads((wb / "experts" / "custom" / "test-user-id" / "experts.json").read_text(encoding="utf-8"))
        check("4a experts.json 等于两个单专家 id（用户 id 来自配置）",
              ids == ["aquilair-ontology-forge", "aquilair-skill-forge"], f"{ids}")
        installed = json.loads((wb / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        check("4a installed_plugins 里 ontology@my-experts 的 version 为 1.0.0",
              installed.get("plugins", {}).get("aquilair-ontology-forge@my-experts", [{}])[0].get("version") == "1.0.0",
              "")
        backups = list((runtime / "backup").glob("workbuddy-plugin-state-*")) if (runtime / "backup").is_dir() else []
        check("4a 备份目录恰一个且名字以 workbuddy-plugin-state- 开头", len(backups) == 1,
              f"{[b.name for b in backups]}")
        check("4a 备份内含三份登记文件",
              bool(backups) and all((backups[0] / f).is_file()
                                    for f in ("marketplace.json", "experts.json", "installed_plugins.json")),
              "")
        stage_names = ({p.name for p in (runtime / ".stage").iterdir()}
                       if (runtime / ".stage").is_dir() else set())
        check("4a 暂存目录 .stage/ 下有两个包目录", stage_names == set(SINGLE_PACKAGE_NAMES),
              f"{sorted(stage_names)}")
        #   不写仓库：工作区整棵树与技能工厂仓 tools/release/ 下都不得出现备份/暂存目录
        forbidden = {"backup", ".stage", ".stage-experts"}
        ws_hit = {p.name for p in env.ws.rglob("*") if p.is_dir() and p.name in forbidden}
        check("4a 工作区整棵树无 backup/.stage/.stage-experts 目录", not ws_hit, f"{sorted(ws_hit)}")
        release_hit = {p.name for p in (REPO_ROOT / "tools" / "release").iterdir() if p.name in forbidden}
        check("4a tools/release/ 下无 backup/.stage/.stage-experts 目录", not release_hit, f"{sorted(release_hit)}")

        #   4b. 团队安装 dry-run：四个业务包的装配计划逐包出现（hub 仓路径来自配置）
        code, out = _run_script(fake_home, INSTALL_TEAM, "--dry-run")
        check("4b 退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        for name in HUB_PACKAGE_NAMES:
            check(f"4b 输出含一行「[装配] {name} v1.0.0」",
                  any(f"[装配] {name} v1.0.0" in line for line in out.splitlines()), out[-500:])

        #   4c. --status：六个插件名齐；仓库 HEAD 段恰为三个仓库名且无单独成词的 aquilair-ontology
        code, out = _run_script(fake_home, REFRESH_SCRIPT, "--status")
        check("4c 退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        check("4c 输出含六个插件名",
              all(name in out for name in SINGLE_PACKAGE_NAMES + HUB_PACKAGE_NAMES),
              f"缺 {[name for name in SINGLE_PACKAGE_NAMES + HUB_PACKAGE_NAMES if name not in out]}")
        # head_section：「==== 仓库 HEAD ====」段——标题行之后到下一个空行之间
        head_section = ""
        lines = out.splitlines()
        for i, line in enumerate(lines):
            if line.strip() == "==== 仓库 HEAD ====":
                body = []
                for follow in lines[i + 1:]:
                    if not follow.strip():
                        break
                    body.append(follow)
                head_section = "\n".join(body)
                break
        repos_in_head = {line.split()[0] for line in head_section.splitlines() if line.strip()}
        check("4c 仓库 HEAD 段的仓库名恰为三个（目录名即仓库名）",
              repos_in_head == {"aquilair-ontology-forge", "aquilair-business-hub", "aquilair-skill-forge"},
              f"{sorted(repos_in_head)}")
        check("4c 仓库 HEAD 段不存在单独成词的 aquilair-ontology",
              not re.search(r"(?<!-)aquilair-ontology(?!-)", head_section), head_section)

        #   4d. --install-hooks：三个夹具仓库各得一个发版门控 pre-push，路径取自本次执行环境
        code, out = _run_script(fake_home, REFRESH_SCRIPT, "--install-hooks")
        check("4d 退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        expected_refresh = str((REPO_ROOT / "tools" / "release" / "refresh_aquilair.py").resolve()).replace("\\", "/")
        expected_py = sys.executable.replace("\\", "/")
        for repo in (env.ontology_repo, env.hub_repo, env.forge_repo):
            hook = repo / ".git" / "hooks" / "pre-push"
            check(f"4d pre-push 钩子存在 {repo.name}", hook.is_file(), "")
            if not hook.is_file():
                continue
            hook_text = hook.read_text(encoding="utf-8")
            check(f"4d REFRESH 指向仓库内刷新脚本 {repo.name}",
                  _hook_var(hook_text, "REFRESH") == expected_refresh, _hook_var(hook_text, "REFRESH"))
            check(f"4d PY 等于执行命令的解释器 {repo.name}",
                  _hook_var(hook_text, "PY") == expected_py, _hook_var(hook_text, "PY"))
            check(f"4d 钩子内容含 refs/tags/v* 门控 {repo.name}", "refs/tags/v*" in hook_text, "")


def _strip_forge_channel(fake_home: Path) -> None:
    """从伪用户目录的安装登记里摘掉业务锻造师技能通道登记（模拟首次刷新或登记被摘）。

    Args:
        fake_home: 伪用户目录（其 .workbuddy/plugins/installed_plugins.json 被改写）。
    """
    path = fake_home / ".workbuddy" / "plugins" / "installed_plugins.json"  # path：伪用户目录的安装登记文件
    data = json.loads(path.read_text(encoding="utf-8"))
    data["plugins"].pop(FORGE_CHANNEL_KEY, None)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def case_t5(check) -> None:
    """T5 首次刷新：业务锻造师技能通道登记不存在时，整链刷新一次成功并补建登记。"""
    with tempfile.TemporaryDirectory(prefix="wb-refresh-t5-") as tmp:
        env = _make_e2e_env(Path(tmp))
        fake_home = env.fake_home
        wb = fake_home / ".workbuddy"  # wb：伪用户目录下的 WorkBuddy 宿主目录
        # 团队安装脚本第 4 步校验会调用 hub 仓口径闸门：夹具里放替身，让校验链走通
        (env.hub_repo / "tools").mkdir()
        (env.hub_repo / "tools" / "check_principles.py").write_text(GATE_STUB, encoding="utf-8")
        installed_path = wb / "plugins" / "installed_plugins.json"  # installed_path：伪用户目录的安装登记文件

        #   5a. 首次刷新（先摘掉技能通道登记）：整链一次成功，不出现通道登记缺失的校验失败
        _strip_forge_channel(fake_home)
        code, out = _run_script(fake_home, REFRESH_SCRIPT)
        check("5a 首次刷新退出码为 0", code == 0, f"退出码={code}\n{out[-900:]}")
        check("5a 输出含「✅ 刷新完成」且不含「❌ 有失败项」",
              "✅ 刷新完成" in out and "❌ 有失败项" not in out, out[-500:])
        check("5a 输出不含技能通道登记缺失的校验失败行", "的安装登记不是 v" not in out, out[-700:])
        check("5a 两个安装脚本均「→ exit 0」且 forge 技能运行时为 ✅",
              out.count("→ exit 0") == 2 and "✅ forge 技能副本" in out, out[-900:])

        #   5b. 技能通道登记已补建：版本与运行时副本路径正确，其余五个包登记齐
        installed = json.loads(installed_path.read_text(encoding="utf-8")).get("plugins", {})  # installed：刷新后的安装登记
        rec = installed.get(FORGE_CHANNEL_KEY, [{}])[0]  # rec：业务锻造师技能通道登记
        check("5b 技能通道登记 version 为 1.0.0", rec.get("version") == "1.0.0", f"{rec}")
        expected_cache = wb / "plugins" / "cache" / "aquilair-forge" / "aquilair-skill-forge" / "1.0.0"  # expected_cache：技能通道运行时副本应落的位置
        check("5b 技能通道登记 installPath 指向 aquilair-forge 市场运行时副本",
              Path(str(rec.get("installPath"))) == expected_cache, f"{rec.get('installPath')}")
        check("5b 技能通道运行时副本清单在位",
              (expected_cache / ".codebuddy-plugin" / "plugin.json").is_file(), "")
        for key in ("aquilair-ontology-forge@my-experts",) + tuple(name + "@my-experts" for name in HUB_PACKAGE_NAMES):
            check(f"5b {key} 登记版本为 1.0.0",
                  installed.get(key, [{}])[0].get("version") == "1.0.0", f"{installed.get(key)}")

        #   5c. 日志落盘且记录了本次刷新的成功结果
        log_path = wb / "logs" / "aquilair-refresh.log"  # log_path：刷新链路日志（伪用户目录内）
        log_text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""  # log_text：日志全文（缺失时为空串）
        check("5c 日志文件已生成", log_path.is_file(), "")
        check("5c 日志含两行「→ exit 0」与 forge 技能运行时结果行",
              log_text.count("→ exit 0") >= 2 and "forge 技能运行时:" in log_text, log_text[-400:])

        #   5d. 幂等：紧接着再刷新一次仍成功
        code, out = _run_script(fake_home, REFRESH_SCRIPT)
        check("5d 第二次刷新退出码为 0", code == 0, f"退出码={code}\n{out[-600:]}")

        #   5e. 登记被摘后刷新：不报失败且登记再次补建
        _strip_forge_channel(fake_home)
        code, out = _run_script(fake_home, REFRESH_SCRIPT)
        check("5e 摘掉登记后刷新退出码为 0", code == 0, f"退出码={code}\n{out[-900:]}")
        installed = json.loads(installed_path.read_text(encoding="utf-8")).get("plugins", {})  # installed：再次刷新后的安装登记
        check("5e 技能通道登记再次补建（version 1.0.0）",
              installed.get(FORGE_CHANNEL_KEY, [{}])[0].get("version") == "1.0.0",
              f"{installed.get(FORGE_CHANNEL_KEY)}")

        #   5f. 状态对比：六个包的仓库 / 卡片 / 技能三列版本全部一致
        code, out = _run_script(fake_home, REFRESH_SCRIPT, "--status")
        flags = [line.split()[-1] for line in out.splitlines()  # flags：六行状态的末列（一致 / 落后 / 缺包）
                 if line.strip().endswith(("一致", "落后", "缺包"))]
        check("5f --status 六行状态全部为「一致」", code == 0 and flags == ["一致"] * 6, f"{flags}")


# ===========三、报告与入口==========
def main() -> int:
    """依次执行全部用例并输出中文报告。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # CASES: (用例标签, 用例函数)——函数接收 check 回调逐断言上报
    cases = [
        ("T1 配置加载", case_t1),
        ("T2 路径推导", case_t2),
        ("T3 缺配置即拒绝", case_t3),
        ("T4 隔离环境端到端", case_t4),
        ("T5 首次刷新", case_t5),
    ]
    failed = False
    for label, case_fn in cases:
        print(f"\n[{label}]")
        checks: list = []

        def check(name, ok, detail=""):
            checks.append((name, ok, detail))

        try:
            case_fn(check)
        except Exception as exc:  # 用例内任何异常都构成该断言组的失败证据，不掩盖
            check("用例执行无异常", False, f"{type(exc).__name__}: {exc}")
        for name, ok, detail in checks:
            print(f"  {name}: {'PASS' if ok else 'FAIL'} ({detail})")
            failed = failed or not ok
    print()
    if failed:
        print("====本机刷新链路测试失败====")
        return 1
    print("====本机刷新链路测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
