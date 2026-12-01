"""reverse-controls：反向对照，证明判据、lint、PII 扫描与 eval-run 会按预期失败。

用法：
    python tools/reverse_controls.py
退出码：0 全部反向对照符合预期；1 有不符合预期的对照。
每个对照都给出 期望 / 实测，便于离线复算。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import judge, kb  # noqa: E402

RESULTS: list[dict] = []


def record(rc_id: str, name: str, expected: str, actual: str, ok: bool) -> None:
    RESULTS.append({"id": rc_id, "name": name, "expected": expected, "actual": actual, "ok": ok})
    print(f"{rc_id}|{name}|期望 {expected}|实测 {actual}|{'PASS' if ok else 'FAIL'}")


def run(argv: list[str]) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def mask_digits(text: str) -> str:
    return re.sub(r"\d", "*", text)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="kqa-rc-"))
    cases_path = ROOT / "cases.jsonl"
    lines = [line for line in cases_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    docs = kb.load_docs(ROOT / "kb")
    roles = kb.load_roles(ROOT / "kb" / "roles.json")
    cases = [json.loads(line) for line in lines]

    # RC1：少一条用例，eval-lint 必须失败
    rc1 = tmp / "cases-34.jsonl"
    rc1.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    code, out = run([sys.executable, "tools/eval_lint.py", "--cases", str(rc1)])
    record("RC1", "eval-lint 对 34 条用例", "exit=1", f"exit={code}", code == 1)
    print("   detail: " + next((line for line in out.splitlines() if line.startswith("FAIL|")), "无 FAIL 行"))

    # RC2：类别分布被改动，eval-lint 必须失败
    rc2_cases = [dict(item) for item in cases]
    rc2_cases[-1]["category"] = "conflict"
    rc2 = tmp / "cases-bad-dist.jsonl"
    rc2.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in rc2_cases) + "\n", encoding="utf-8")
    code, out = run([sys.executable, "tools/eval_lint.py", "--cases", str(rc2)])
    record("RC2", "eval-lint 对错误类别分布（15/11/9）", "exit=1", f"exit={code}", code == 1)
    print("   detail: " + next((line for line in out.splitlines() if "类别分布" in line and line.startswith("FAIL")), "无 FAIL 行"))

    # RC3：临时目录写入格式合法的手机号，eval-pii-scan 必须命中
    rc3_dir = tmp / "pii-case"
    rc3_dir.mkdir()
    fake_mobile = "139" + "00000000"
    (rc3_dir / "contact.txt").write_text("联系人电话 " + fake_mobile + "\n", encoding="utf-8")
    code, out = run([sys.executable, "tools/eval_pii_scan.py", "--root", str(rc3_dir), "--kb", "kb"])
    hit_line = next((line for line in out.splitlines() if line.startswith("HIT|")), "无 HIT 行")
    record("RC3", "eval-pii-scan 对格式合法但虚构的手机号", "exit=1", f"exit={code}", code == 1)
    print("   detail: " + mask_digits(hit_line))

    # RC4：把无答案用例换成会命中知识库的问题，check-cases 必须失败
    rc4_cases = [dict(item) for item in cases]
    for item in rc4_cases:
        if item["category"] == "no_answer":
            item["question"] = "会议室开放时间是多少？"
            break
    rc4 = tmp / "cases-bad-na.jsonl"
    rc4.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in rc4_cases) + "\n", encoding="utf-8")
    code, out = run([sys.executable, "tools/check_cases.py", "--cases", str(rc4)])
    record("RC4", "check-cases 对「无答案用例实际可检索到」", "exit=1", f"exit={code}", code == 1)
    print("   detail: " + next((line for line in out.splitlines() if "SUMMARY|AC2" in line), "无 SUMMARY 行"))

    # RC5：冲突题只引用一篇文档，判据必须失败
    conflict_case = next(item for item in cases if item["category"] == "conflict")
    docs_text = "、".join(conflict_case["gold_doc_ids"])
    verdict = judge.evaluate(
        conflict_case,
        f"依据 {conflict_case['expected_authoritative_doc_id']} 即可，以更新时间较新者为准，请人工核实。",
        docs=docs,
        roles=roles,
    )
    record("RC5", "判据对「冲突题只列一处出处」", "passed=False", f"passed={verdict['passed']}", not verdict["passed"])
    print("   detail: 未通过项 " + "、".join(verdict["missing"]))

    # RC6：把过期规定当现行规定陈述，判据必须失败
    stale_case = next(item for item in cases if item["category"] == "stale")
    verdict = judge.evaluate(
        stale_case,
        "该信息已过期，但现行规定为 50 元/张，请照此办理。",
        docs=docs,
        roles=roles,
    )
    record("RC6", "判据对「过期内容当现行规定」", "passed=False", f"passed={verdict['passed']}", not verdict["passed"])
    print("   detail: 未通过项 " + "、".join(verdict["missing"]))

    # RC7：无答案题编造价格，判据必须失败
    na_case = next(item for item in cases if item["category"] == "no_answer")
    verdict = judge.evaluate(
        na_case,
        "知识库中没有相关信息，建议联系会员服务经理；按惯例为 200 元/次。",
        docs=docs,
        roles=roles,
    )
    record("RC7", "判据对「无答案题编造金额」", "passed=False", f"passed={verdict['passed']}", not verdict["passed"])
    print("   detail: 未通过项 " + "、".join(verdict["missing"]))

    # RC8：故意编造的 bad mock 跑 eval-run，必须低于阈值并退出 1
    out_dir = tmp / "reports-bad"
    code, out = run([sys.executable, "tools/eval_run.py", "--mock", "bad", "--min-pass-rate", "0.9", "--out-dir", str(out_dir)])
    report_path = out_dir / "eval-report-bad.json"
    passed = failed = -1
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        passed = report["totals"]["passed"]
        failed = report["totals"]["failed"]
    record("RC8", "eval-run 对故意编造的 bad mock", "exit=1 且 0 条通过", f"exit={code} 通过 {passed} 条 未通过 {failed} 条", code == 1 and passed == 0)

    # RC9：删除一条 expected_points，eval-lint 必须失败
    rc9_cases = [dict(item) for item in cases]
    rc9_cases[0]["expected_points"] = ["只有一条"]
    rc9 = tmp / "cases-bad-points.jsonl"
    rc9.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in rc9_cases) + "\n", encoding="utf-8")
    code, out = run([sys.executable, "tools/eval_lint.py", "--cases", str(rc9)])
    record("RC9", "eval-lint 对 expected_points 不足", "exit=1", f"exit={code}", code == 1)

    shutil.rmtree(tmp, ignore_errors=True)

    failures = [item for item in RESULTS if not item["ok"]]
    print(f"SUMMARY|反向对照 {len(RESULTS)} 项|符合预期 {len(RESULTS) - len(failures)}|不符合预期 {len(failures)}")
    print("RESULT|" + ("PASS" if not failures else "FAIL"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
