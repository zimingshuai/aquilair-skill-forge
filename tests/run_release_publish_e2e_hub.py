"""hub 多包发版同步飞书端到端自测运行器（薄 runner）：流程编排、清理与退出码。

用例与夹具在独立模块（断言与用例逻辑与拆分前一致）：
  · release_publish_e2e_testkit.py——环境搭建 / 运行 / check-failed 断言上报；
  · release_publish_e2e_hub_cases.py——hub 多包目录发现线（v0.8.0 全链 + 幂等重跑）；
  · release_publish_e2e_hub_p4.py——P4 新包接入轮（新增第五包目录、配置零改毛发 v0.9.0）；
  · release_publish_e2e_forge_cases.py——技能工厂③线（单包 v0.3.4 全链）。

主要 Input（全部命令行传入）：--changelog-doc / --install-doc 两篇验收靶副本地址、
--notify-chat 通知群、--identity 通知身份（默认 bot）、--hub-repo（hub 仓根，默认
被测仓同父目录下的 aquilair-business-hub，用于取真实打包脚本）。
主要 Output：控制台打印两条发版完整输出、重跑输出、逐项断言结果、两份副本各阶段
版本号；结束时以 bot 身份撤回本次全部测试消息并删除两份验收靶副本（授权前缀）。
进程退出码 0 = 全部断言通过且清理完成。
"""

import argparse
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级，注入 tools/release 导入路径以复用飞书原语
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

from release_publish_e2e_testkit import check, failed
import release_publish_e2e_testkit as testkit
import release_publish_feishu as feishu
from release_publish_e2e_hub_cases import rerun_hub_publish, run_hub_release, setup_hub_fixture
from release_publish_e2e_forge_cases import run_forge_release, setup_forge_fixture


# ===========一、清理（撤回测试消息、删除验收靶）===========
def cleanup(args, t_start: datetime) -> None:
    """撤回本次 e2e 时间窗口内发出的全部测试通知（bot 身份）并删除两份验收靶副本。

    匹配按「发送者 = bot + create_time 落在本轮窗口内」——post 消息的 content 在
    落库后经 lark-cli 读取会变为占位符，按内容匹配不可靠；分钟级时间戳区分多条通知。

    Args:
        args: 命令行参数（通知群、两靶地址、两线 label）。
        t_start: 本轮 e2e 开始时刻（窗口起点，含 1 分钟时钟余量）。
    """
    payload = feishu._run_cli(["im", "+chat-messages-list", "--chat-id", args.notify_chat,
                               "--order", "desc", "--page-size", "50", "--no-reactions",
                               "--page-all"], identity="user")
    window = []  # 窗口内本 bot 发出的未删消息 (message_id, create_time, deleted)
    for item in payload["data"]["messages"]:
        sender = item.get("sender") or {}  # 发送者（bot 消息 id_type 为 app_id）
        created = datetime.strptime(item.get("create_time", ""), "%Y-%m-%d %H:%M")
        #   create_time 是分钟级截断：窗口起点前移 1 分钟，避免发送时刻的秒数被截断而漏抓
        if sender.get("id_type") == "app_id" and created >= t_start - timedelta(minutes=1) \
                and item.get("deleted") != "True":
            window.append((item["message_id"], item.get("create_time"), item.get("deleted")))
    check("测试通知恰三条且重跑不重发（hub 两条、工厂一条）", len(window) == 3,
          f"命中={len(window)} {window}")
    for message_id, created, _ in window:
        #   --yes：工作令明确授权撤回本次 e2e 测试消息（bot 为群主），高危确认随令生效
        result = feishu._run_cli(["im", "messages", "delete", "--message-id", message_id, "--yes"],
                                 identity="bot")
        print(f"====撤回测试消息====: {message_id}（创建 {created}，ok={result.get('ok')}）")
    for doc_url in (args.changelog_doc, args.install_doc):
        token = doc_url.rstrip("/").rsplit("/", 1)[-1]  # 从 docx URL 提取文件 token
        #   --yes：工作令明确授权删除「【验收靶·可删】」前缀副本，高危确认随令生效
        result = feishu._run_cli(["drive", "+delete", "--file-token", token, "--type", "docx", "--yes"],
                                 identity="user")
        print(f"====删除验收靶====: {token}（ok={result.get('ok')}）")
        check(f"删除验收靶 {token}", result.get("ok") is True, str(result)[:200])


# ===========二、主流程===========
def main() -> int:
    """执行多包与③线端到端自测：发版 → 断言 → 重跑 → 新包接入轮 → 清理。

    Returns:
        进程退出码：0 = 全部断言通过且清理完成；1 = 存在失败断言。
    """
    parser = argparse.ArgumentParser(description="hub 多包与业务锻造师③线发版同步飞书端到端自测（只写验收靶副本）")
    parser.add_argument("--changelog-doc", required=True, help="版本记录验收靶副本地址")
    parser.add_argument("--install-doc", required=True, help="主文档验收靶副本地址")
    parser.add_argument("--notify-chat", required=True, help="通知群 id（oc_…）")
    parser.add_argument("--identity", default="bot", help="通知发送身份（user / bot）")
    parser.add_argument("--hub-repo", default=None,
                        help="hub 仓根（默认被测仓同父目录下的 aquilair-business-hub）")
    args = parser.parse_args()
    if not args.hub_repo:  # hub 仓根缺省：与被测仓同父目录（同名固定仓库名，非配置类常量）
        args.hub_repo = REPO_ROOT.parent / "aquilair-business-hub"
    #   e2e 专用 label 每轮带时间戳后缀：幂等键跨轮隔离（实测撤回后的同键发送会命中已删消息，
    #   复用 label 会让下一轮通知静默不发出），也保证真实 label 的幂等键不被测试消息污染
    stamp = datetime.now().strftime("%m%d%H%M")  # 时间戳后缀（月日时分，6 位）
    args.hub_label = f"aquilair-business-hub-e2e-{stamp}"
    args.forge_label = f"aquilair-skill-forge-e2e-{stamp}"
    t_start = datetime.now()  # 本轮窗口起点（撤回匹配用）
    revisions = {}  # 两份副本各阶段版本号（before / after_hub / after_p4 / after_forge）
    try:
        with tempfile.TemporaryDirectory(prefix="release-e2e-hub-") as tmp:
            base = Path(tmp)  # 环境根目录（结束自动清理）
            hub_repo = testkit._make_env(base / "hub")
            setup_hub_fixture(hub_repo, args, date.today().isoformat())
            revisions["before"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
            run_hub_release(hub_repo, args)
            revisions["after_hub"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
            rerun_hub_publish(hub_repo, args)
            #   P4「新包接入零手工」轮：新增第五包目录、配置一字不改，发 v0.9.0
            from release_publish_e2e_hub_p4 import add_fifth_package_and_release
            add_fifth_package_and_release(hub_repo, args)
            revisions["after_p4"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
            rerun_hub_publish(hub_repo, args, version="v0.9.0")  # 新包轮幂等重跑
            forge_repo = testkit._make_env(base / "forge")
            setup_forge_fixture(forge_repo, args)
            run_forge_release(forge_repo, args)
            revisions["after_forge"] = tuple(feishu.read_doc(url)[0] for url in (args.changelog_doc, args.install_doc))
    finally:
        print("====两份验收靶各阶段版本号====")
        for stage, values in revisions.items():
            print(f"  {stage}: 版本记录={values[0]} 主文档={values[1]}")
        print("====清理：撤回测试消息与删除验收靶====")
        try:
            cleanup(args, t_start)
        except Exception as exc:  # 清理失败必须如实暴露，不掩盖
            failed.append(f"清理失败：{type(exc).__name__}: {exc}")
            print(f"====清理失败====: {type(exc).__name__}: {exc}")
    if failed:
        print("====端到端自测失败====")
        for item in failed:
            print(f"  {item}")
        return 1
    print("====端到端自测通过====: 多包线全链 + 幂等重跑零写入 + 新包接入轮 + 工厂③线全链 + 清理完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
