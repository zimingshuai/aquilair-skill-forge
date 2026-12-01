"""发版同步飞书测试运行器（薄 runner）：注册各用例模块并统一执行与报告。

用例与夹具在独立模块（断言与用例逻辑与拆分前一致）：
  · release_publish_tests_core.py——T1~T7 单包线（版本节 / notes_plain / 工件 /
    配置校验 / 幂等键 / release_record 不触发发布 / release_publish 只读预览）；
  · release_publish_tests_multi.py——T8 / T9 多包显式清单（组合版本 / 配置校验）与
    多包夹具；release_publish_tests_multi_steps.py——T10 / T11 多包步骤；
  · release_publish_tests_p4.py 与 release_publish_tests_p4_docs.py——P4 新包接入
    （发现 / 有效顺序 / 目录发现模式校验 / 区段再生成 / B6 兜底 / A2 条目作用域确认）；
  · release_publish_testkit.py——三仓环境与提交、运行、断言上报共用工具。

主要 Input：上述用例模块（函数级导入与子进程运行；T7 对真实文档只读）。
主要 Output：中文逐用例逐断言 PASS/FAIL 报告（====发版同步飞书测试通过/失败==== 定界）；
进程退出码全过为 0、任一 FAIL 为 1。全程只在系统临时目录建仓写文件，不碰任何真实仓库。
"""

import sys
from pathlib import Path

# REPO_ROOT：仓库根目录——tests/ 与 tools/ 同级；testkit 内部完成 tools/release 导入路径注入，
# 此处再注入一次保证 runner 直接导入 tools/release 模块（如无）时同样可用
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tools" / "release"))

from release_publish_tests_core import CORE_CASES
from release_publish_tests_multi import MULTI_CASES
from release_publish_tests_multi_steps import MULTI_STEPS_CASES
from release_publish_tests_p4 import P4_CASES as P4_CORE_CASES
from release_publish_tests_p4_docs import P4_CASES as P4_DOCS_CASES


# ===========一、报告与入口===========
def main() -> int:
    """依次执行全部用例并输出中文报告。

    Returns:
        进程退出码：全部 PASS 为 0，任一 FAIL 为 1（不汇总放行）。
    """
    # CASES: (用例标签, 用例函数)——函数接收 check 回调逐断言上报
    cases = CORE_CASES + MULTI_CASES + MULTI_STEPS_CASES + P4_CORE_CASES + P4_DOCS_CASES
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
        print("====发版同步飞书测试失败====")
        return 1
    print("====发版同步飞书测试通过====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
