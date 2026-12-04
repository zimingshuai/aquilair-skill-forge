"""P4 新包接入零手工的发现与配置校验用例（T12 发现函数 / T13 有效顺序 / T14 模式校验）。

主要 Input：tools/release/release_publish_discover.py（发现与有效顺序）、
tools/release/release_config.py（配置加载）；T12b 的标签内发现在系统临时目录自建三仓
环境（与主测试同构，只读标签不碰飞书）；T12e 另造旧布局标签（包在
workbuddy/experts-src/<包>/、清单为包根级 plugin.json）验证 legacy_before 迁移声明。
主要 Output：check 回调逐断言上报（PASS/FAIL 由主测试运行器统一打印）。
全程只在系统临时目录建目录/建仓写文件，不碰任何真实仓库与飞书。
"""

import json
import sys
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径（与主测试一致）
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

from release_config import ReleaseConfigError, load_release_config
from release_publish_discover import (
    discover_packages,
    discover_packages_from_tag,
    effective_order,
    ordered_by,
    read_source_versions_tag,
    tag_uses_legacy_layout,
)

# ORDER_FOUR：四包有效顺序配置（与 hub 现行 order 一致）
ORDER_FOUR = ["fnb-inventory-analyst", "mfg-transfer-planner", "launch-poc-advisor",
              "xgimi-supply-demand-balancer"]


# ===========一、本地夹具辅助===========
def _make_pkg_dir(base: Path, name: str, manifest: dict | None | str) -> Path:
    """造一个包目录（manifest 为 dict 写清单 / None 不写 / str 写原文当坏 JSON）。

    新布局：清单位于 <包>/.codebuddy-plugin/plugin.json（与本体仓、技能工厂仓一致）。

    Args:
        base: 包根目录（已存在）。
        name: 子目录名。
        manifest: 清单内容形态。
    Returns:
        子目录路径。
    """
    pkg_dir = base / name  # 包子目录
    pkg_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = pkg_dir / ".codebuddy-plugin" / "plugin.json"  # 新布局清单位置
    if isinstance(manifest, dict):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    elif isinstance(manifest, str):
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(manifest, encoding="utf-8")
    return pkg_dir


def _manifest(name: str, version: str = "1.0.0") -> dict:
    """构造合法包清单字典。"""
    return {"name": name, "version": version}


def _expect_discover_error(check, name: str, keyword: str, action) -> None:
    """断言 action 抛出含关键字的异常（发现函数的 ReleasePublishError）。"""
    try:
        action()
        check(f"{name}抛错", False, "未抛异常")
    except Exception as exc:  # 发现函数失败统一抛异常，关键字匹配即通过
        check(f"{name}抛错", keyword in str(exc), f"{type(exc).__name__}: {str(exc)[:160]}")


# ===========二、T12 发现函数===========
def case_t12(check) -> None:
    """T12 发现函数：合法 / 缺清单 / 缺字段 / name≠目录名 / 版本非法 / order 未发现名 / 空目录。"""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="p4-disc-") as tmp:
        base = Path(tmp)  # 包根目录
        _make_pkg_dir(base, "beta-tool", _manifest("beta-tool", "0.2.0"))
        _make_pkg_dir(base, "alpha-scout", _manifest("alpha-scout", "1.0.0"))
        (base / "loose-file.txt").write_text("不是目录", encoding="utf-8")  # 文件条目应被忽略
        check("合法发现按字母序", discover_packages(base) == ["alpha-scout", "beta-tool"],
              str(discover_packages(base)))
        check("order 优先 + 未列字母序", discover_packages(base, ["beta-tool"]) ==
              ["beta-tool", "alpha-scout"], str(discover_packages(base, ["beta-tool"])))
        _make_pkg_dir(base, "gamma-empty", None)  # 缺清单子目录（无 plugin.json）
        _expect_discover_error(check, "缺清单", "包清单不存在", lambda: discover_packages(base))
    with tempfile.TemporaryDirectory(prefix="p4-disc2-") as tmp2:
        base = Path(tmp2)
        _make_pkg_dir(base, "pkg-a", {"name": "pkg-a"})  # 缺 version 字段
        _expect_discover_error(check, "缺字段", "name/version", lambda: discover_packages(base))
    with tempfile.TemporaryDirectory(prefix="p4-disc3-") as tmp3:
        base = Path(tmp3)
        _make_pkg_dir(base, "pkg-a", _manifest("other-name"))  # name 与目录名不一致
        _expect_discover_error(check, "name≠目录名", "不一致", lambda: discover_packages(base))
    with tempfile.TemporaryDirectory(prefix="p4-disc4-") as tmp4:
        base = Path(tmp4)
        _make_pkg_dir(base, "pkg-a", _manifest("pkg-a", "v1.2.3"))  # 版本形态非法
        _expect_discover_error(check, "版本非法", "数字.数字.数字", lambda: discover_packages(base))
    with tempfile.TemporaryDirectory(prefix="p4-disc4b-") as tmp4b:
        base = Path(tmp4b)
        _make_pkg_dir(base, "pkg-b", "{bad json")  # 坏 JSON（独立目录，避免被前面的包抢先报错）
        _expect_discover_error(check, "坏 JSON", "解析失败", lambda: discover_packages(base))
    with tempfile.TemporaryDirectory(prefix="p4-disc5-") as tmp5:
        base = Path(tmp5)
        _make_pkg_dir(base, "pkg-a", _manifest("pkg-a"))
        _expect_discover_error(check, "order 含未发现名", "未被发现",
                              lambda: discover_packages(base, ["pkg-a", "ghost-pkg"]))
        _expect_discover_error(check, "目录不存在", "不存在",
                              lambda: discover_packages(base / "no-such-dir"))
    with tempfile.TemporaryDirectory(prefix="p4-disc6-") as tmp6:
        _expect_discover_error(check, "空目录零包", "没有发现任何包子目录",
                              lambda: discover_packages(Path(tmp6)))


def case_t12b(check) -> None:
    """T12b 标签内发现：两代标签各自发现；标签内缺清单报错；旧集合宽松排序。"""
    from release_publish_testkit import _commit_file, temp_env
    with temp_env("p4-t12b-") as env:
        for name in ("fnb-inventory-analyst", "mfg-transfer-planner"):
            _commit_file(env.repo, f"{name}/.codebuddy-plugin/plugin.json",
                         json.dumps(_manifest(name)), "chore: 包清单")
        import subprocess
        def _tag(tag: str) -> None:
            _commit_file(env.repo, "CHANGELOG.md", f"## {tag}（2026-01-01）｜发版\n- 基线\n",
                         f"chore(release): {tag}")
            subprocess.run(["git", "-C", str(env.repo), "tag", tag], check=True)
        _tag("v0.6.0")
        _commit_file(env.repo, "zenith-demand-scout/.codebuddy-plugin/plugin.json",
                     json.dumps(_manifest("zenith-demand-scout", "0.1.0")), "chore: 第五包")
        _tag("v0.6.1")
        old = discover_packages_from_tag(env.repo, "v0.6.0", ".")
        check("标签内发现旧集合（两包字母序）", old == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(old))
        new = discover_packages_from_tag(env.repo, "v0.6.1", ".", ORDER_FOUR)
        check("标签内发现现集合（order 序内包在前 + 新包字母序追加）",
              new == ["fnb-inventory-analyst", "mfg-transfer-planner", "zenith-demand-scout"], str(new))
        check("旧集合宽松排序（order 含新包不算错误）",
              ordered_by(old, ORDER_FOUR + ["zenith-demand-scout"]) ==
              ["fnb-inventory-analyst", "mfg-transfer-planner"], "")
        _commit_file(env.repo, "broken-pkg/README.md", "破包无清单\n",
                     "chore: 无清单包目录")
        import subprocess
        subprocess.run(["git", "-C", str(env.repo), "tag", "v0.6.2"], check=True)
        _expect_discover_error(check, "标签内缺清单", "包清单不存在",
                              lambda: discover_packages_from_tag(env.repo, "v0.6.2", "."))
        _expect_discover_error(check, "标签内无此目录", "无此包目录",
                              lambda: discover_packages_from_tag(env.repo, "v0.6.0", "no/such/dir"))


def case_t12c(check) -> None:
    """T12c non_package_dirs 发现行为（快照内）：登记忽略 / 未登记报错 / 登记不存在
    报错 / 隐藏目录忽略 / 登记目录里的杂项不打包。"""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="p4-disc7-") as tmp:
        base = Path(tmp)  # 包根目录（模拟 dir="." 的仓库根形态：包目录与登记目录并存）
        _make_pkg_dir(base, "beta-tool", _manifest("beta-tool", "0.2.0"))
        _make_pkg_dir(base, "alpha-scout", _manifest("alpha-scout", "1.0.0"))
        _make_pkg_dir(base, "tools", None)  # 登记目录（无清单）：登记后被忽略，不报错
        (base / "tools" / "misc.txt").write_text("登记目录里的杂项", encoding="utf-8")
        (base / "tools" / "nested").mkdir()  # 登记目录里的嵌套杂项同样不进打包集合
        (base / ".hidden-cache").mkdir()  # 隐藏目录（无清单）：按规则直接忽略
        (base / "loose-file.txt").write_text("文件条目忽略", encoding="utf-8")
        check("登记目录与隐藏目录被忽略，只发现两包（登记目录杂项不打包）",
              discover_packages(base, None, ["tools"]) == ["alpha-scout", "beta-tool"],
              str(discover_packages(base, None, ["tools"])))
        _expect_discover_error(check, "未登记的无清单目录报错指名", "tools",
                              lambda: discover_packages(base))
        _expect_discover_error(check, "登记不存在的目录报错", "non_package_dirs",
                              lambda: discover_packages(base, None, ["tools", "ghost-dir"]))
        _expect_discover_error(check, "登记名指向文件报错", "non_package_dirs",
                              lambda: discover_packages(base, None, ["loose-file"]))
    with tempfile.TemporaryDirectory(prefix="p4-disc8-") as tmp2:
        base = Path(tmp2)
        _make_pkg_dir(base, "pkg-a", _manifest("pkg-a"))
        (base / ".hidden-no-manifest").mkdir()  # 隐藏目录无清单：忽略不报错
        check("隐藏目录被忽略（无清单也不报错）", discover_packages(base) == ["pkg-a"], "")
        check("空登记表等价未登记", discover_packages(base, None, []) == ["pkg-a"], "")


def case_t12d(check) -> None:
    """T12d 标签内 dir="." 与 non_package_dirs：根目录发现、登记目录忽略、登记不存在报错、未登记无清单目录报错。"""
    from release_publish_testkit import _commit_file, temp_env
    with temp_env("p4-t12d-") as env:
        for name in ("fnb-inventory-analyst", "mfg-transfer-planner"):
            _commit_file(env.repo, f"{name}/.codebuddy-plugin/plugin.json",
                         json.dumps(_manifest(name)), "chore: 包清单")
        _commit_file(env.repo, "tools/notes.txt", "登记目录杂项\n", "chore: 登记目录")
        _commit_file(env.repo, "aquilair-knowledge/SNAPSHOT.md", "# 快照\n", "chore: 知识快照")
        import subprocess
        subprocess.run(["git", "-C", str(env.repo), "tag", "v0.6.0"], check=True)
        listed = discover_packages_from_tag(env.repo, "v0.6.0", ".", None,
                                            ["tools", "aquilair-knowledge"])
        check("标签内 dir=. 发现两包（登记目录忽略）",
              listed == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(listed))
        _expect_discover_error(check, "标签内登记不存在目录报错", "non_package_dirs",
                              lambda: discover_packages_from_tag(env.repo, "v0.6.0", ".",
                                                                 None, ["tools", "ghost"]))
        _expect_discover_error(check, "标签内未登记无清单目录报错", "aquilair-knowledge",
                              lambda: discover_packages_from_tag(env.repo, "v0.6.0", "."))


def case_t12e(check) -> None:
    """T12e 旧布局迁移声明（legacy_before）：判断函数边界；早于分界的标签按旧布局
    发现与读版本；不早于分界按现行布局；未配置时与现状一致（不碰旧布局）；旧布局
    纪律不变（缺清单报错指名、order 宽松应用）。"""
    from release_publish_testkit import _commit_file, temp_env
    import subprocess
    # legacy：迁移声明夹具——v0.7.0 之前的发版标签是旧布局（包在 workbuddy/experts-src、清单为包根级 plugin.json）
    legacy = {"tag": "v0.7.0", "dir": "workbuddy/experts-src", "manifest": "plugin.json"}
    check("判断函数：早于分界适用旧布局", tag_uses_legacy_layout("v0.6.0", legacy) is True, "")
    check("判断函数：等于分界不适用旧布局", tag_uses_legacy_layout("v0.7.0", legacy) is False, "")
    check("判断函数：未配置恒为现行布局", tag_uses_legacy_layout("v0.6.0", None) is False, "")
    with temp_env("p4-t12e-") as env:
        #   1. 旧布局夹具：提交两个包根级清单并打早于分界的标签 v0.6.0
        for name, ver in (("fnb-inventory-analyst", "1.2.0"), ("mfg-transfer-planner", "1.1.0")):
            _commit_file(env.repo, f"workbuddy/experts-src/{name}/plugin.json",
                         json.dumps(_manifest(name, ver)), "chore: 旧布局包清单")
        subprocess.run(["git", "-C", str(env.repo), "tag", "v0.6.0"], check=True)
        #   2. 旧布局包目录下新增无清单子目录后打 v0.6.1（验证缺清单报错指名的纪律不变）
        _commit_file(env.repo, "workbuddy/experts-src/legacy-misc/notes.txt", "无清单杂项\n",
                     "chore: 旧布局无清单目录")
        subprocess.run(["git", "-C", str(env.repo), "tag", "v0.6.1"], check=True)
        #   3. 迁移：新布局包进 plugins/ 并打分界标签 v0.7.0（旧布局目录原样留在历史里）
        for name in ("fnb-inventory-analyst", "mfg-transfer-planner"):
            _commit_file(env.repo, f"plugins/{name}/.codebuddy-plugin/plugin.json",
                         json.dumps(_manifest(name, "1.3.0")), "chore: 新布局包清单")
        subprocess.run(["git", "-C", str(env.repo), "tag", "v0.7.0"], check=True)
        #   4. ① 早于分界：发现与读版本按旧布局成功（plugins/ 在旧标签里不存在，命中即证明走了旧布局）
        old_names = discover_packages_from_tag(env.repo, "v0.6.0", "plugins", None, None, legacy)
        check("早于分界按旧布局发现两包",
              old_names == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(old_names))
        old_versions = read_source_versions_tag(env.repo, "v0.6.0", "plugins", old_names, legacy)
        check("早于分界按旧布局读版本",
              old_versions == {"fnb-inventory-analyst": "1.2.0", "mfg-transfer-planner": "1.1.0"},
              str(old_versions))
        #   4b. 现行布局登记套到旧布局标签上：登记只属于现行布局，旧布局发现忽略它——
        #       真实业务仓场景（登记的是 plugins/ 下两个纯 ZCode 插件，旧布局包目录
        #       workbuddy/experts-src 下没有它们；不忽略会误报「登记目录不存在」）
        legacy_with_reg = discover_packages_from_tag(env.repo, "v0.6.0", "plugins",
                                                     None, ["pure-zcode-plugin"], legacy)
        check("旧布局忽略现行布局登记（登记目录不在旧包目录也不报错）",
              legacy_with_reg == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(legacy_with_reg))
        _expect_discover_error(check, "旧布局缺清单目录报错指名", "legacy-misc",
                               lambda: discover_packages_from_tag(env.repo, "v0.6.1", "plugins",
                                                                  None, None, legacy))
        ordered = discover_packages_from_tag(env.repo, "v0.6.0", "plugins", ORDER_FOUR, None, legacy)
        check("旧布局 order 宽松应用（order 含新包不算错误）",
              ordered == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(ordered))
        #   5. ② 不早于分界（等于分界）：按现行布局发现与读版本
        new_names = discover_packages_from_tag(env.repo, "v0.7.0", "plugins", None, None, legacy)
        check("不早于分界按现行布局发现两包",
              new_names == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(new_names))
        new_versions = read_source_versions_tag(env.repo, "v0.7.0", "plugins", new_names, legacy)
        check("不早于分界按现行布局读版本",
              new_versions == {"fnb-inventory-analyst": "1.3.0", "mfg-transfer-planner": "1.3.0"},
              str(new_versions))
        #   6. ③ 未配置 legacy_before：行为与现状一致——旧标签按现行布局报错（不碰旧布局）
        _expect_discover_error(check, "未配置时旧标签按现行布局报错", "无此包目录",
                               lambda: discover_packages_from_tag(env.repo, "v0.6.0", "plugins"))
        unconf = discover_packages_from_tag(env.repo, "v0.7.0", "plugins")
        check("未配置时新标签照常发现",
              unconf == ["fnb-inventory-analyst", "mfg-transfer-planner"], str(unconf))


# ===========三、T13 有效顺序===========
def case_t13(check) -> None:
    """T13 有效顺序：order 优先 + 未列字母序追加；order 缺省全字母序；order 含未发现名报错。"""
    discovered = ["charlie", "alpha", "bravo"]  # 发现集合（字母序输入）
    check("order 序优先 + 未列字母序", effective_order(discovered, ["bravo"]) ==
          ["bravo", "alpha", "charlie"], "")
    check("全列入按 order 序", effective_order(discovered, ["charlie", "alpha", "bravo"]) ==
          ["charlie", "alpha", "bravo"], "")
    check("order 缺省全字母序", effective_order(discovered, None) == ["alpha", "bravo", "charlie"], "")
    check("order 空表全字母序", effective_order(discovered, []) == ["alpha", "bravo", "charlie"], "")
    try:
        effective_order(discovered, ["alpha", "ghost"])
        check("order 含未发现名报错", False, "未抛异常")
    except Exception as exc:
        check("order 含未发现名报错", "ghost" in str(exc) and "未被发现" in str(exc), str(exc)[:120])
    check("ordered_by 宽松排序跳过 order 缺项", ordered_by(["bravo", "alpha"], ["ghost", "bravo"]) ==
          ["bravo", "alpha"], "")


# ===========四、T14 配置模式校验===========
def _source_install() -> dict:
    """构造 packages_source 形态的合法 install 段（含 profile_template 与分组标题）。"""
    return {
        "table_header": "安装包", "manifest_row_marker": "fnb-inventory-analyst",
        "columns": {"package": 0, "version": 1, "content": 2},
        "note_heading_prefix": "更新说明（", "note_prefix": "①业务应用",
        "note_template": "<p>①业务应用——{notes}（见 3.1）</p>",
        "current_state_prefix": "现行形态（",
        "packages_source": {"dir": ".",
                            "name_template": "{package_name}-{version_number}.zip",
                            "order": list(ORDER_FOUR)},
        "attachment_group_heading": "业务应用包：",
        "profile_template": "一域一独立专家：{experts}；支持一键安装链接（见 3.1）",
    }


def _full_with_install(install: dict) -> dict:
    """以给定 install 段拼一份完整配置（record/overview/artifacts/notify 用占位）。"""
    return {
        "remotes": ["up", "mirror"], "label": "aquilair-business-hub",
        "changelog_doc_url": "https://fake.example/docx/ChangelogFake",
        "install_doc_url": "https://fake.example/docx/InstallFake",
        "record": {"group_heading": "业务应用包记录：", "title_prefix": "业务应用包"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（",
                     "row_label": "业务应用 · 四独立专家包",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": install,
        "artifacts": [{"type": "source_snapshot"}, {"type": "diffstat"}],
        "notify": {"target_type": "user", "target_id": "ou_test_placeholder", "identity": "user",
                   "message_template": "**【Aquilair {title} 已发版】**\n\n{changelog_doc_url}"},
    }


def case_t14(check) -> None:
    """T14 模式校验：source 合法通过；互斥 / 缺键 / 模板占位符 / order / profile 三键 / 单包专属键报错。"""
    import copy
    from release_publish_testkit import temp_env
    with temp_env("p4-cfg-") as env:
        config_path = env.base / "cfg.json"  # 变异配置存放路径（repo 为真 git 仓，远程校验可过）
        loaded = load_release_config(env.repo, config_path=_write_cfg(config_path, _source_install()))
        check("packages_source 合法配置通过", loaded is not None and
              loaded["install"]["packages_source"]["dir"] == ".", "")
        no_order = copy.deepcopy(_source_install())
        del no_order["packages_source"]["order"]  # order 可选：缺省合法
        check("order 缺省合法", load_release_config(env.repo, config_path=_write_cfg(config_path, no_order)) is not None, "")
        with_dirs = copy.deepcopy(_source_install())  # non_package_dirs 合法：登记目录名数组
        with_dirs["packages_source"]["non_package_dirs"] = ["tools", "vendors"]
        loaded_dirs = load_release_config(env.repo, config_path=_write_cfg(config_path, with_dirs))
        check("non_package_dirs 合法通过且原样保留", loaded_dirs is not None and
              loaded_dirs["install"]["packages_source"]["non_package_dirs"] == ["tools", "vendors"], "")
        empty_dirs = copy.deepcopy(_source_install())  # 空登记表：没有需要登记的目录，合法
        empty_dirs["packages_source"]["non_package_dirs"] = []
        check("non_package_dirs 空数组合法",
              load_release_config(env.repo, config_path=_write_cfg(config_path, empty_dirs)) is not None, "")
        cases = []  # (用例名, 变异后 install, 消息必须含的关键字)
        def _mutate(name: str, keyword: str, mutate) -> None:
            mutated = copy.deepcopy(_source_install())  # 逐例深拷贝后变异
            mutate(mutated)
            cases.append((name, mutated, keyword))
        def _put(install: dict, key: str, value) -> None:
            install[key] = value
        _mutate("packages 与 packages_source 互斥", "互斥",
                lambda i: _put(i, "packages", [{"manifest": "x/plugin.json",
                                                "package_name_template": "x-{version_number}.zip"}]))
        _mutate("packages_source 与单包模板互斥", "package_name_template",
                lambda i: _put(i, "package_name_template", "x-{version_number}.zip"))
        _mutate("packages_source 与安装步骤前缀互斥", "install_step_prefix",
                lambda i: _put(i, "install_step_prefix", "解压 "))
        _mutate("dir 缺失", "缺少必填键", lambda i: i["packages_source"].pop("dir"))
        _mutate("name_template 缺失", "缺少必填键", lambda i: i["packages_source"].pop("name_template"))
        _mutate("模板缺 {package_name}", "{package_name}",
                lambda i: i["packages_source"].__setitem__("name_template", "{version_number}.zip"))
        _mutate("模板缺 {version_number}", "{version_number}",
                lambda i: i["packages_source"].__setitem__("name_template", "{package_name}.zip"))
        _mutate("order 空数组", "非空字符串数组", lambda i: i["packages_source"].__setitem__("order", []))
        _mutate("order 重复", "重复项",
                lambda i: i["packages_source"].__setitem__("order", ORDER_FOUR[:3] + ORDER_FOUR[:1]))
        _mutate("order 非字符串项", "必须是字符串",
                lambda i: i["packages_source"].__setitem__("order", [1, 2]))
        _mutate("non_package_dirs 非数组", "必须是字符串数组",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", "tools"))
        _mutate("non_package_dirs 项以 . 开头", "不得以 . 开头",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", ["tools", ".hidden"]))
        _mutate("non_package_dirs 项含 / 分隔符", "路径分隔符",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", ["a/b"]))
        _mutate("non_package_dirs 项含反斜杠分隔符", "路径分隔符",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", ["a\\b"]))
        _mutate("non_package_dirs 重复项", "重复项",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", ["tools", "tools"]))
        _mutate("non_package_dirs 非字符串项", "必须是字符串",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", [1]))
        _mutate("non_package_dirs 空字符串项", "非空字符串",
                lambda i: i["packages_source"].__setitem__("non_package_dirs", [""]))
        #   legacy_before 旧布局迁移声明：合法通过原样保留 + 缺键 / tag 形态 / 未知键 / 不是对象负路径
        legacy_base = {"tag": "v0.7.3", "dir": "workbuddy/experts-src", "manifest": "plugin.json"}
        with_legacy = copy.deepcopy(_source_install())
        with_legacy["packages_source"]["legacy_before"] = dict(legacy_base)
        loaded_legacy = load_release_config(env.repo, config_path=_write_cfg(config_path, with_legacy))
        check("legacy_before 合法通过且原样保留", loaded_legacy is not None and
              loaded_legacy["install"]["packages_source"]["legacy_before"] == legacy_base, "")
        for absent_key in ("tag", "dir", "manifest"):  # 三键任一缺失都报缺少必填键
            broken = {k: v for k, v in legacy_base.items() if k != absent_key}
            _mutate(f"legacy_before 缺 {absent_key}", "缺少必填键",
                    lambda i, b=broken: i["packages_source"].__setitem__("legacy_before", b))
        _mutate("legacy_before tag 形态非法（无 v 前缀）", "发版标签形态",
                lambda i: i["packages_source"].__setitem__("legacy_before",
                                                           {**legacy_base, "tag": "0.7.3"}))
        _mutate("legacy_before tag 形态非法（版本少段）", "发版标签形态",
                lambda i: i["packages_source"].__setitem__("legacy_before",
                                                           {**legacy_base, "tag": "v0.7"}))
        _mutate("legacy_before tag 空字符串", "非空字符串",
                lambda i: i["packages_source"].__setitem__("legacy_before",
                                                           {**legacy_base, "tag": ""}))
        _mutate("legacy_before 含未知键", "不属于迁移声明的键",
                lambda i: i["packages_source"].__setitem__("legacy_before",
                                                           {**legacy_base, "extra": 1}))
        _mutate("legacy_before 不是对象", "必须是 JSON 对象",
                lambda i: i["packages_source"].__setitem__("legacy_before", "v0.7.3"))
        _mutate("profile_template 缺 {experts}", "{experts}",
                lambda i: i.__setitem__("profile_template", "一域一独立专家列表"))
        _mutate("profile_template 多花括号", "花括号",
                lambda i: i.__setitem__("profile_template", "{experts} 与 {extra}"))
        _mutate("profile_template 与 lead 并存", "不得再出现",
                lambda i: i.__setitem__("profile_lead", "业务应用"))
        _mutate("attachment_group_heading 非字符串", "必须是字符串",
                lambda i: i.__setitem__("attachment_group_heading", 123))
        _mutate("source 形态缺 profile 组", "缺少必填键",
                lambda i: (i.pop("profile_template")))
        solo = {  # 单包模式（无 packages_source）出现多包专属键
            "table_header": "安装包", "manifest_row_marker": "aquilair-ontology-forge-",
            "package_name_template": "aquilair-ontology-forge-{version_number}.zip",
            "install_step_prefix": "解压 aquilair-ontology-forge-",
            "columns": {"package": 0, "version": 1, "content": 2},
            "profile_lead": "本体锻造师", "profile_body": "：本体建模流水线",
            "note_heading_prefix": "更新说明（", "note_prefix": "②本体锻造师",
            "note_template": "<p>②本体锻造师 {version}——{notes}（见 3.2）</p>",
            "current_state_prefix": "现行形态（",
        }
        for key in ("attachment_group_heading", "profile_template"):
            cases.append((f"单包模式出现 {key}", {**solo, key: "业务应用包：" if "heading" in key else "{experts}"},
                key))
        #   packages_source 与单包键并存的场景已由「packages_source 与单包模板互斥」用例覆盖
        #   （packages_source 在场即多包声明，报错语义为单包专属键不得出现）
        for name, install, keyword in cases:
            try:
                result = load_release_config(env.repo, config_path=_write_cfg(config_path, install))
                check(f"{name}报错", False, f"未抛异常，返回 {str(result)[:60]}")
            except ReleaseConfigError as exc:
                check(f"{name}报错", keyword in str(exc), str(exc)[:160])


def _write_cfg(config_path: Path, install: dict) -> Path:
    """把完整配置（以给定 install 段拼装）写入配置文件并返回路径。"""
    config_path.write_text(json.dumps(_full_with_install(install), ensure_ascii=False),
                           encoding="utf-8")
    return config_path


# P4_CASES：本文件用例清单（主测试运行器注册执行）
P4_CASES = [("T12 发现函数", case_t12), ("T12b 标签内发现", case_t12b),
            ("T12c non_package_dirs 发现行为", case_t12c), ("T12d 标签内 dir=. 与登记目录", case_t12d),
            ("T12e 旧布局迁移声明", case_t12e),
            ("T13 有效顺序", case_t13), ("T14 目录发现模式校验", case_t14)]
