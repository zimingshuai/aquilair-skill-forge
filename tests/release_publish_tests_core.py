"""发版同步飞书单包线用例（T1~T7）：版本节解析、notes_plain、工件产出、配置校验、
幂等键、release_record 不触发发布与 release_publish 只读预览。

主要 Input：tools/release/release_publish*.py（函数级导入与 sys.executable 子进程运行）；
每个用例在系统临时目录自建三仓环境（testkit.temp_env），造两个发版标签（默认 v0.6.0 / v0.6.1）
与假的打包脚本、清单；T7 对两篇真实文档只读预览，预览对象取真实文档当前版本的下一修订版。
主要 Output：经 check 回调逐断言上报（PASS/FAIL 由 runner 统一打印）；全程只在
系统临时目录建仓写文件，不碰任何真实仓库；T7 对真实文档只读。
"""

import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

from release_publish_testkit import (NOTE_V061, PACK_MANIFEST, PACK_SCRIPT, PUBLISH,
                                     RELEASE_RECORD, _commit_file, _expect_error, _git,
                                     _run_tool, _snapshot_repo, _write_full_config, temp_env)
from release_publish import (build_artifacts, export_snapshot, plain_notes,
                             previous_release_tag, read_version_section,
                             resolve_package_name, verify_publish_ready)
from release_publish_docs import ReleasePublishError, build_idempotency_key
from release_config import ReleaseConfigError, load_release_config
import release_publish_feishu as feishu


# ===========一、单包夹具===========
def _full_config(changelog_url="https://fake.example/docx/ChangelogFake",
                 install_url="https://fake.example/docx/InstallFake", notify=None) -> dict:
    """构造一份完整合法的发布配置（可按需覆盖文档地址与通知目标）。

    Args:
        changelog_url: 版本记录文档地址。install_url: 主文档地址。
        notify: 覆盖 notify 对象；None 用占位目标（不碰飞书）。
    Returns:
        配置字典。
    """
    return {
        "remotes": ["up", "mirror"], "label": "aquilair-ontology-forge",
        "changelog_doc_url": changelog_url, "install_doc_url": install_url,
        "record": {"group_heading": "本体锻造师记录：", "title_prefix": "本体锻造师"},
        "overview": {"table_header": "插件包", "title_prefix": "一、当前版本总览（", "row_label": "本体锻造师（aquilair-ontology-forge）",
                     "columns": {"version": 1, "date": 2, "summary": 4}},
        "install": {"table_header": "安装包", "manifest_row_marker": "aquilair-ontology-forge-",
                    "package_name_template": "aquilair-ontology-forge-{version_number}.zip",
                    "columns": {"package": 0, "version": 1, "content": 2}, "profile_lead": "本体锻造师",
                    "profile_body": "（WorkBuddy 专家卡「天鹰·本体实施专家」）：本体建模流水线技能",
                    "note_heading_prefix": "更新说明（", "note_prefix": "②本体锻造师",
                    "note_template": "<p><b>②本体锻造师 {version}</b>——{notes}（见 3.2）</p>",
                    "install_step_prefix": "解压 aquilair-ontology-forge-", "current_state_prefix": "现行形态（"},
        "artifacts": [{"type": "source_snapshot"},
                      {"type": "command", "command": ["{python}", PACK_SCRIPT, "--out", "{out_dir}"],
                       "manifest": PACK_MANIFEST},
                      {"type": "diffstat"}],
        "notify": notify or {"target_type": "user", "target_id": "ou_test_placeholder", "identity": "user",
                             "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"},
    }


def _pack_script(mode: str) -> str:
    """生成假打包脚本源码（ok 正常产出 / fail 非零退出 / none 不产出文件）。

    Args:
        mode: 脚本行为模式。
    Returns:
        脚本源码文本。
    """
    body = {"ok": '    out = Path(args.out) / f"aquilair-ontology-forge-{version}.zip"\n'
                  '    out.write_bytes(b"fake package content")\n    print(f"打包完成 {out.name}")\n',
            "fail": '    print("模拟打包失败：磁盘空间不足")\n    sys.exit(2)\n',
            "none": '    print("运行结束但没有产出文件")\n'}[mode]  # 各模式的函数体
    return ('"""测试用假打包脚本：按同目录清单 version 产出安装包 zip。"""\n'
            'import argparse, json, sys\nfrom pathlib import Path\n\n\ndef main() -> int:\n'
            '    parser = argparse.ArgumentParser(); parser.add_argument("--out", required=True)\n'
            '    args = parser.parse_args()\n'
            '    manifest = Path(__file__).resolve().parents[1] / ".codebuddy-plugin" / "plugin.json"\n'
            '    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]\n'
            + body + '    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main())\n')


def _make_release_tags(env, notes_v061: str = NOTE_V061, manifest_version: str = "0.6.1",
                       pack_mode: str = "ok", push_mirror: bool = True,
                       versions: tuple = ("v0.6.0", "v0.6.1")) -> None:
    """造两个发版标签（各自有 CHANGELOG 版本节）并推远程。

    Args:
        env: 三仓环境（配置须已提交）。notes_v061: 本次发版的版本节正文。
        manifest_version: 清单里的 version 字段（负面用例可故意写错）。
        pack_mode: 假打包脚本行为模式（ok / fail / none）。
        push_mirror: False 时本次标签不推 mirror（造远程缺失场景）。
        versions: (上一发版标签, 本次发版标签)，默认 v0.6.0 / v0.6.1。
    """
    base_tag, tag = versions  # base_tag：上一发版标签；tag：本次发版标签
    _commit_file(env.repo, PACK_SCRIPT, _pack_script(pack_mode), "chore: 打包脚本")
    _commit_file(env.repo, PACK_MANIFEST,
                 json.dumps({"name": "ontology-forge", "version": manifest_version}, ensure_ascii=False),
                 "chore: 插件清单")
    changelog = f"## {base_tag}（2026-01-01）｜发版 tag `{base_tag}`\n- 基线版本\n"
    _commit_file(env.repo, "CHANGELOG.md", changelog, f"chore(release): {base_tag}")
    _git(env.repo, "tag", base_tag)
    changelog = f"## {tag}（2026-01-02）｜发版 tag `{tag}`\n{notes_v061}\n\n{changelog}"
    _commit_file(env.repo, "CHANGELOG.md", changelog, f"chore(release): {tag}")
    _git(env.repo, "tag", tag)
    _git(env.repo, "push", "up", "master", base_tag, tag)
    if push_mirror:
        _git(env.repo, "push", "mirror", "master", base_tag, tag)


def _setup_full(env, notes_v061: str = NOTE_V061, manifest_version: str = "0.6.1",
                pack_mode: str = "ok", push_mirror: bool = True, config: dict | None = None,
                versions: tuple = ("v0.6.0", "v0.6.1")) -> None:
    """一步到位：完整配置 + 假打包资产 + 两个发版标签（标准测试环境）。

    Args:
        env: 三仓环境。notes_v061 / manifest_version / pack_mode / push_mirror / versions: 透传给 _make_release_tags。
        config: 覆盖配置；None 用默认完整配置。
    """
    _write_full_config(env, config or _full_config())
    _make_release_tags(env, notes_v061, manifest_version, pack_mode, push_mirror, versions)


def _artifacts_in_temp(env) -> list:
    """在临时目录里对环境仓库跑完整工件产出（负面用例的执行体）。

    Args:
        env: 三仓环境。
    Returns:
        工件路径列表。
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        snapshot = export_snapshot(env.repo, workdir, "v0.6.1")
        artifacts_dir = workdir / "artifacts"  # 工件输出目录
        artifacts_dir.mkdir()
        return build_artifacts(env.repo, snapshot, artifacts_dir, _full_config(),
                               "v0.6.1", previous_release_tag(env.repo, "v0.6.1"))


# ===========二、T1~T5 函数级用例===========
def case_t1(check) -> None:
    """T1 版本节解析：列表/单段正文、版本不存在、正文为空、读标签而非工作区。"""
    with temp_env("pub-t1-") as env:
        _setup_full(env)
        date, notes = read_version_section(env.repo, "v0.6.1")
        check("日期取自标题行", date == "2026-01-02", date)
        check("多行列表正文读出", notes.startswith("- 飞书发布联调版"), notes[:40])
        _expect_error(check, "版本不存在", "版本节", lambda: read_version_section(env.repo, "v9.9.9"))
        with temp_env("pub-t1b-") as env2:
            _setup_full(env2, notes_v061="单段正文发版要点")
            _, notes2 = read_version_section(env2.repo, "v0.6.1")
            check("单段正文原样返回", notes2 == "单段正文发版要点", notes2)
        with temp_env("pub-t1c-") as env3:
            _setup_full(env3, notes_v061="   ")
            _expect_error(check, "正文为空", "正文为空", lambda: read_version_section(env3.repo, "v0.6.1"))
        (env.repo / "CHANGELOG.md").write_text("工作区被改掉\n", encoding="utf-8")
        _, notes4 = read_version_section(env.repo, "v0.6.1")
        check("读标签内容不受工作区影响", notes4.startswith("- 飞书发布联调版"), notes4[:40])


def case_t2(check) -> None:
    """T2 notes_plain：列表连接、去标记、链接留字、单段原样。"""
    markdown = ("- **一**：要点`code`\n- 二见[文档](https://example.com/a)\n"
                "> 三引用\n1. 四编号\n2) 五括号\n")
    expected = "一：要点code；二见文档；三引用；四编号；五括号"
    check("多行列表以「；」连接并去标记", plain_notes(markdown) == expected, plain_notes(markdown))
    check("单段正文原样", plain_notes("纯文本一段要点") == "纯文本一段要点", "")
    check("空行被去掉", plain_notes("- 甲\n\n- 乙") == "甲；乙", plain_notes("- 甲\n\n- 乙"))


def case_t3(check) -> None:
    """T3 工件：快照清单、diffstat、打包工件与清单校验、各负面路径。"""
    with temp_env("pub-t3-") as env:
        _setup_full(env)
        check("上一发版标签为 v0.6.0", previous_release_tag(env.repo, "v0.6.1") == "v0.6.0", "")
        with tempfile.TemporaryDirectory() as tmp:
            workdir, artifacts_dir = Path(tmp), Path(tmp) / "artifacts"  # 临时工作与工件目录
            artifacts_dir.mkdir()
            snapshot = export_snapshot(env.repo, workdir, "v0.6.1")
            artifacts = build_artifacts(env.repo, snapshot, artifacts_dir, _full_config(), "v0.6.1", "v0.6.0")
            with zipfile.ZipFile(artifacts_dir / "aquilair-ontology-forge-v0.6.1-src.zip") as archive:
                names = {name for name in archive.namelist() if not name.endswith("/")}  # 文件条目（排除目录条目）
            expected = {f"aquilair-ontology-forge-v0.6.1/{name}"
                        for name in _git(env.repo, "ls-tree", "-r", "--name-only", "v0.6.1").splitlines()}
            check("源码快照清单等于 ls-tree+前缀", names == expected,
                  f"多={sorted(names - expected)[:3]} 少={sorted(expected - names)[:3]}")
            check("快照不含 .git", not any(".git" in name for name in names), "")
            diffstat = (artifacts_dir / "aquilair-ontology-forge-v0.6.1-diffstat.txt").read_text(encoding="utf-8")
            check("diffstat 含两标签间改动文件", "CHANGELOG.md" in diffstat, diffstat[:120])
            packaged = [a for a in artifacts if a.name == "aquilair-ontology-forge-0.6.1.zip"]
            check("打包工件产出", len(packaged) == 1 and packaged[0].is_file(), f"{[a.name for a in artifacts]}")
    with temp_env("pub-t3b-") as env2:  # 清单版本与标签不一致
        _setup_full(env2, manifest_version="9.9.9")
        _expect_error(check, "清单版本不一致", "不一致", lambda: _artifacts_in_temp(env2))
    with temp_env("pub-t3c-") as env3:  # 打包脚本非零退出（消息含其输出）
        _setup_full(env3, pack_mode="fail")
        _expect_error(check, "打包脚本非零", "模拟打包失败", lambda: _artifacts_in_temp(env3))
    with temp_env("pub-t3d-") as env4:  # 打包脚本不产出文件
        _setup_full(env4, pack_mode="none")
        _expect_error(check, "打包无产出", "没有在工件目录产出", lambda: _artifacts_in_temp(env4))
    with temp_env("pub-t3e-") as env5:  # 只有一个发版标签
        _write_full_config(env5, _full_config())
        _make_release_tags(env5)
        _git(env5.repo, "tag", "-d", "v0.6.0")
        _expect_error(check, "找不到上一发版标签", "找不到上一发版标签",
                      lambda: previous_release_tag(env5.repo, "v0.6.1"))
    with temp_env("pub-t3f-") as env6:  # 标签未推到某个远程
        _setup_full(env6, push_mirror=False)
        _expect_error(check, "标签未推远程", "未在全部远程一致",
                      lambda: verify_publish_ready(env6.repo, _full_config(), "v0.6.1"))


def case_t4(check) -> None:
    """T4 配置校验：完整配置通过；逐类坏配置报错且消息含键名或原因。"""
    with temp_env("pub-t4-") as env:
        base = _full_config()  # 完整合法配置（逐例深拷贝后变异）
        config_path = env.base / "cfg.json"  # 变异配置的存放路径
        config_path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        loaded = load_release_config(env.repo, config_path=config_path)
        check("完整配置通过且返回整字典",
              isinstance(loaded, dict) and loaded["label"] == "aquilair-ontology-forge",
              str(loaded)[:80] if loaded else "None")
        import copy  # 深拷贝构造变异用例
        doubled = copy.deepcopy(base)  # command 可多项（如专家包打包 + 独立技能 zip 打包各一条）
        doubled["artifacts"].append({"type": "command",
                                     "command": ["{python}", PACK_SCRIPT, "--out", "{out_dir}"],
                                     "manifest": base["artifacts"][1]["manifest"]})
        config_path.write_text(json.dumps(doubled, ensure_ascii=False), encoding="utf-8")
        check("两个 command 工件合法通过",
              isinstance(load_release_config(env.repo, config_path=config_path), dict), "")
        cases = []  # (用例名, 变异后配置, 消息必须含的关键字)
        for missing in ("label", "record", "notify", "artifacts"):
            mutated = copy.deepcopy(base)
            del mutated[missing]
            cases.append((f"缺 {missing}", mutated, missing))
        for obj_key, inner in (("record", "group_heading"), ("install", "note_template"),
                               ("notify", "identity"), ("overview", "columns")):
            mutated = copy.deepcopy(base)
            del mutated[obj_key][inner]
            cases.append((f"缺 {obj_key}.{inner}", mutated, inner))
        mutated = copy.deepcopy(base); mutated["label"] = 123; cases.append(("label 类型错误", mutated, "label"))
        mutated = copy.deepcopy(base)
        mutated["install"]["package_name_template"] = "aquilair-ontology-forge.zip"; cases.append(("包名模板缺占位符", mutated, "{version_number}"))
        mutated = copy.deepcopy(base)
        mutated["install"]["note_template"] = "<p>{version}{notes} 与 {extra}</p>"; cases.append(("note_template 多花括号", mutated, "花括号"))
        mutated = copy.deepcopy(base); mutated["overview"]["columns"] = {"version": 1, "date": 1, "summary": 4}; cases.append(("列号重复", mutated, "重复"))
        mutated = copy.deepcopy(base)
        mutated["artifacts"][1]["command"] = ["{python}", PACK_SCRIPT]; cases.append(("command 缺 {out_dir}", mutated, "{out_dir}"))
        mutated = copy.deepcopy(base); mutated["extra_top"] = 1; cases.append(("未知顶层键", mutated, "extra_top"))
        mutated = copy.deepcopy(base); mutated["install"]["extra_inner"] = 1; cases.append(("未知对象内键", mutated, "extra_inner"))
        mutated = copy.deepcopy(base); mutated["changelog_doc_url"] = "http://example.com/x"; cases.append(("地址非 https", mutated, "https://"))
        mutated = copy.deepcopy(base); mutated["label"] = "l" * 40; cases.append(("幂等键超长", mutated, "超过上限"))
        mutated = copy.deepcopy(base); mutated["notify"]["identity"] = "admin"; cases.append(("identity 非法", mutated, "identity"))
        for name, config_dict, keyword in cases:
            config_path.write_text(json.dumps(config_dict, ensure_ascii=False), encoding="utf-8")
            try:
                result = load_release_config(env.repo, config_path=config_path)
                check(f"{name}报错", False, f"未抛异常，返回 {str(result)[:60]}")
            except ReleaseConfigError as exc:
                check(f"{name}报错", keyword in str(exc), str(exc)[:160])


def case_t5(check) -> None:
    """T5 幂等键：形如 <label>-<标签>；包名模板解析。"""
    key = build_idempotency_key("aquilair-ontology-forge", "v0.6.1")
    check("幂等键形如 label-标签", key == "aquilair-ontology-forge-v0.6.1", key)
    check("包名模板解析", resolve_package_name(_full_config(), "v0.6.1") == "aquilair-ontology-forge-0.6.1.zip", "")


# ===========三、T6~T7 子进程用例===========
def case_t6(check) -> None:
    """T6 release_record --dry-run（已启用）不触发发布：无「飞书发布」字样、仓库无变化。"""
    with temp_env("pub-t6-") as env:
        _setup_full(env)
        before = _snapshot_repo(env)
        code, out = _run_tool(env.repo, RELEASE_RECORD, "--version", "v0.6.1", "--note", "重复发版", "--dry-run")
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-400:]}")
        check("输出不含「飞书发布」", "飞书发布" not in out, out[-300:])
        check("仓库无变化", _snapshot_repo(env) == before, "")


def _current_doc_version(changelog_url: str) -> str:
    """读真实《版本与更新记录》总览表里本体锻造师行的当前版本（如 v0.6.2）。

    Args:
        changelog_url: 《版本与更新记录》文档地址。
    Returns:
        当前版本格文本（已 strip）。
    """
    config = _full_config()  # config：夹具配置（行名与列号须与真实文档现状一致）
    _revision, _raw, tree = feishu.read_doc(changelog_url)
    table = feishu.find_unique_table(tree, config["overview"]["table_header"])
    row = feishu.find_unique_row(table, config["overview"]["row_label"])
    cells = [child for child in row if child.tag == "td"]  # cells：该行的正文格
    return feishu.visible_text(cells[config["overview"]["columns"]["version"]]).strip()


def _next_patch(version: str) -> str:
    """版本号修订位加一（v0.6.2 → v0.6.3）；不是 vX.Y.Z 形态即抛错指名。

    Args:
        version: 真实文档里的当前版本（v 前缀）。
    Returns:
        下一修订版的发版标签。
    Raises:
        ValueError: 版本不是 vX.Y.Z 形态时抛出。
    """
    matched = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", version)  # matched：版本三段的解析结果
    if not matched:
        raise ValueError(f"真实文档总览表的当前版本「{version}」不是 vX.Y.Z 形态")
    return f"v{matched[1]}.{matched[2]}.{int(matched[3]) + 1}"


def case_t7(check) -> None:
    """T7 release_publish --dry-run（对两篇真实文档只读预览）：退出 0、输出判断字样、仓库与文档版本号不变。

    预览对象取真实文档当前版本的下一修订版，基线标签取当前版本——文档里的旧包名、旧附件卡片
    因此都在位，各定位点与真实发版时一致；真实发版后文档当前版本前移，本用例自动跟随。
    """
    notify = {"target_type": "chat", "target_id": "oc_ea88fe744b5407fa06e4aa08e53235a3", "identity": "bot",
              "message_template": "**【Aquilair {title} 已发版】**\n\n变更要点：\n{notes}\n\n{changelog_doc_url}"}
    # T7 靶：两篇真实文档（dry-run 只读不写，永久有效；此前用的 P2 验收靶副本已按授权删除）
    real_urls = ("https://fxfl684lngi.feishu.cn/wiki/L4KKwjNgmiLl6Xkyr5ycyYqGnig",
                 "https://fxfl684lngi.feishu.cn/wiki/HMY7wsA9qiWPJRkuQYmcfKRnnxf")
    current = _current_doc_version(real_urls[0])  # current：真实文档总览表里的当前版本
    target = _next_patch(current)  # target：预览的发版标签（当前版本的下一修订版）
    notes = f"- 只读预览联调：基于真实文档当前版本 {current} 的下一修订版\n"  # notes：夹具版本节正文
    with temp_env("pub-t7-") as env:
        _setup_full(env, notes_v061=notes, manifest_version=target[1:], versions=(current, target),
                    config=_full_config(changelog_url=real_urls[0], install_url=real_urls[1], notify=notify))
        revisions_before = tuple(feishu.read_doc(url)[0] for url in real_urls)  # 运行前文档版本号
        before = _snapshot_repo(env)
        code, out = _run_tool(env.repo, PUBLISH, "--version", target, "--dry-run")
        check("退出码为 0", code == 0, f"退出码={code}\n{out[-500:]}")
        check("输出不含「飞书发布失败」", "飞书发布失败" not in out, out[-500:])
        check("输出含条目标题", f"本体锻造师 {target}（2026-01-02）" in out, "")
        check("输出含各工件文件名", f"aquilair-ontology-forge-{target}-src.zip" in out
              and f"aquilair-ontology-forge-{target}-diffstat.txt" in out
              and f"aquilair-ontology-forge-{target[1:]}.zip" in out, "")
        check("输出含「将写入」", "将写入" in out, out[-500:])
        check("仓库无变化", _snapshot_repo(env) == before, "")
        revisions_after = tuple(feishu.read_doc(url)[0] for url in real_urls)  # 运行后文档版本号
        check("两篇真实文档版本号不变", revisions_after == revisions_before,
              f"前={revisions_before} 后={revisions_after}（只读预览不写文档；运行期间若有人在编辑这两篇文档会误报，重跑即可）")


# CORE_CASES：本文件用例清单（runner 注册执行）
CORE_CASES = [("T1 版本节解析", case_t1), ("T2 notes_plain 转换", case_t2),
              ("T3 工件产出与校验", case_t3), ("T4 配置校验", case_t4), ("T5 幂等键", case_t5),
              ("T6 release_record --dry-run 不触发发布", case_t6),
              ("T7 release_publish --dry-run 只读预览", case_t7)]
