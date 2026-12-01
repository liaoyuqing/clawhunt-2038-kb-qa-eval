"""verify-all：一键复跑全部检查并生成机读证据。

用法：
    python tools/verify_all.py --out docs/checks
产物：
    docs/checks/*.log         每个检查的原始输出（UTF-8）
    docs/checks/ac-evidence.log  逐条 AC 证据，格式 AC编号|状态项|期望值|实测值|证据文件
    docs/checks/summary.json     关键计数与退出码
退出码：0 全部符合预期；1 有检查不符合预期。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import kb  # noqa: E402

STEPS = (
    ("stats-generate", "stats.log", ["tools/eval_stats.py"], 0),
    ("stats-check", "stats-check.log", ["tools/eval_stats.py", "--check"], 0),
    ("ac1-eval-lint", "ac1-eval-lint.log", ["tools/eval_lint.py"], 0),
    ("ac1-eval-pii-scan", "ac1-eval-pii-scan.log", ["tools/eval_pii_scan.py"], 0),
    ("ac3-check-docs", "ac3-check-docs.log", ["tools/check_docs.py"], 0),
    ("ac2-ac3-check-cases", "ac2-ac3-check-cases.log", ["tools/check_cases.py"], 0),
    ("unittest", "unittest.log", ["-m", "unittest", "discover", "-s", "tests", "-v"], 0),
    ("ac4-eval-run-echo", "ac4-eval-run.log", ["tools/eval_run.py", "--mock", "echo"], 0),
    ("rc-bad-mock", "rc-bad-mock.log", ["tools/eval_run.py", "--mock", "bad", "--min-pass-rate", "0.9"], 1),
    ("reverse-controls", "reverse-controls.log", ["tools/reverse_controls.py"], 0),
)


def run_step(argv: list[str]) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    command = [sys.executable, *argv]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
    output = (proc.stdout or "") + (proc.stderr or "")
    header = "COMMAND: " + " ".join(command[1:]) + "\n"
    return proc.returncode, header + output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="verify-all：一键复跑并生成证据")
    parser.add_argument("--out", default="docs/checks")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = yaml.safe_load((ROOT / "suite.yaml").read_text(encoding="utf-8"))
    cases = kb.read_jsonl(ROOT / "cases.jsonl")
    docs = kb.load_docs(ROOT / "kb")

    exits: dict[str, int] = {}
    step_failures: list[str] = []
    for name, log_name, argv_step, expected in STEPS:
        code, output = run_step(argv_step)
        (out_dir / log_name).write_text(output, encoding="utf-8")
        exits[name] = code
        ok = code == expected
        step_failures.append(name) if not ok else None
        print(f"STEP|{name}|expected={expected}|actual={code}|{'PASS' if ok else 'FAIL'}")

    def log(name: str) -> str:
        return "docs/checks/" + name

    stats = json.loads((ROOT / "stats" / "distribution.json").read_text(encoding="utf-8"))
    zero_hit = 0
    pair_hit = 0
    stale_only = 0
    for case in cases:
        hits = [hit["doc_id"] for hit in kb.retrieve(docs, case["question"], suite["retrieval"]["top_k"])]
        if case["category"] == "no_answer":
            zero_hit += 1 if not hits and not case["gold_doc_ids"] else 0
        elif case["category"] == "conflict":
            pair_hit += 1 if set(hits) == set(case["gold_doc_ids"]) and len(hits) == 2 else 0
        else:
            stale_only += 1 if hits == case["gold_doc_ids"] else 0

    report = json.loads((ROOT / "reports" / "eval-report.json").read_text(encoding="utf-8"))
    bad_report_path = ROOT / "reports" / "eval-report-bad.json"
    rc_log = (out_dir / "reverse-controls.log").read_text(encoding="utf-8")
    rc_summary = re.search(r"SUMMARY\|反向对照 (\d+) 项\|符合预期 (\d+)\|不符合预期 (\d+)", rc_log)
    unit_log = (out_dir / "unittest.log").read_text(encoding="utf-8")
    unit_ran = re.search(r"Ran (\d+) tests", unit_log)
    unit_ok = bool(re.search(r"^OK", unit_log, re.MULTILINE))

    counts = {name: sum(1 for case in cases if case["category"] == name) for name in ("no_answer", "conflict", "stale")}
    add_docs = [doc for doc in docs if doc.get("added_for")]
    add_conflict = [doc for doc in add_docs if doc.get("conflict_group")]
    add_stale = [doc for doc in add_docs if doc.get("status") == "stale"]
    pairs = len({doc["conflict_group"] for doc in add_conflict})

    rows = [
        ("AC1", "cases.jsonl 条数", "35", len(cases), "cases.jsonl"),
        ("AC1", "三类分布 no_answer/conflict/stale", "15/10/10", f"{counts['no_answer']}/{counts['conflict']}/{counts['stale']}", "stats/distribution.json"),
        ("AC1", "eval-lint 退出码", "0", exits["ac1-eval-lint"], log("ac1-eval-lint.log")),
        ("AC1", "eval-lint 失败项", "0", _lint_fail_count(out_dir), log("ac1-eval-lint.log")),
        ("AC1", "eval-pii-scan 退出码", "0", exits["ac1-eval-pii-scan"], log("ac1-eval-pii-scan.log")),
        ("AC1", "eval-pii-scan 命中数", "0", _pii_hits(out_dir), log("ac1-eval-pii-scan.log")),
        ("AC1", "单元测试数与结论", "全部通过", f"{unit_ran.group(1) if unit_ran else '?'} 个测试 {('OK' if unit_ok else 'FAILED')}", log("unittest.log")),
        ("AC2", "无答案用例条数", "15", counts["no_answer"], "stats/distribution.json"),
        ("AC2", "无答案用例零命中（gold 为空且关键词无命中）", f"{counts['no_answer']}/{counts['no_answer']}", f"{zero_hit}/{counts['no_answer']}", log("ac2-ac3-check-cases.log")),
        ("AC2", "check-cases 退出码", "0", exits["ac2-ac3-check-cases"], log("ac2-ac3-check-cases.log")),
        ("AC3", "新增文档篇数", "10", len(add_docs), "kb/add_docs.jsonl"),
        ("AC3", "冲突对/过期文档", "3/4", f"{pairs}/{len(add_stale)}", "stats/distribution.json"),
        ("AC3", "冲突用例恰好命中两篇冲突文档", f"{counts['conflict']}/{counts['conflict']}", f"{pair_hit}/{counts['conflict']}", log("ac2-ac3-check-cases.log")),
        ("AC3", "过期用例只命中过期文档", f"{counts['stale']}/{counts['stale']}", f"{stale_only}/{counts['stale']}", log("ac2-ac3-check-cases.log")),
        ("AC3", "check-docs 退出码", "0", exits["ac3-check-docs"], log("ac3-check-docs.log")),
        ("AC4", "echo mock eval-run 退出码", "0", exits["ac4-eval-run-echo"], log("ac4-eval-run.log")),
        ("AC4", "报告判定用例数", "35", report["totals"]["cases"], "reports/eval-report.json"),
        ("AC4", "报告通过数", "35", report["totals"]["passed"], "reports/eval-report.json"),
        ("AC4", "报告文件", "eval-report.md 与 eval-report.json", "存在" if (ROOT / "reports" / "eval-report.md").exists() and (ROOT / "reports" / "eval-report.json").exists() else "缺失", "reports/"),
        ("RC", "反向对照项数", "9", rc_summary.group(1) if rc_summary else "?", log("reverse-controls.log")),
        ("RC", "反向对照符合预期", "9/9", f"{rc_summary.group(2)}/{rc_summary.group(1)}" if rc_summary else "?", log("reverse-controls.log")),
        ("RC", "编造 mock 通过条数", "0", json.loads(bad_report_path.read_text(encoding="utf-8"))["totals"]["passed"] if bad_report_path.exists() else "?", "reports/eval-report-bad.json"),
        ("README", "README 与统计表引用", "一致", "一致" if _readme_consistent() else "不一致", "README.md"),
    ]

    lines = []
    for ac, item, expected, actual, evidence in rows:
        lines.append(f"{ac}|{item}|{expected}|{actual}|{evidence}")
    evidence_text = "\n".join(lines) + "\n"
    (out_dir / "ac-evidence.log").write_text(evidence_text, encoding="utf-8")
    print("EVIDENCE|" + str(out_dir / "ac-evidence.log") + f"|{len(rows)} 行")
    for line in lines:
        print("EV|" + line)

    summary = {
        "suite": suite["id"],
        "steps": exits,
        "counts": counts,
        "add_docs": len(add_docs),
        "conflict_docs": len(add_conflict),
        "stale_docs": len(add_stale),
        "conflict_pairs": pairs,
        "retrieval": {"no_answer_zero_hit": zero_hit, "conflict_pair_hit": pair_hit, "stale_only_hit": stale_only},
        "eval_report": {"cases": report["totals"]["cases"], "passed": report["totals"]["passed"], "mock": report["mock"]},
        "bad_mock_passed": json.loads(bad_report_path.read_text(encoding="utf-8"))["totals"]["passed"] if bad_report_path.exists() else None,
        "reverse_controls": {
            "total": int(rc_summary.group(1)) if rc_summary else None,
            "ok": int(rc_summary.group(2)) if rc_summary else None,
        },
        "unit_tests": {"ran": int(unit_ran.group(1)) if unit_ran else None, "ok": unit_ok},
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("SUMMARY|" + json.dumps({k: summary[k] for k in ("counts", "retrieval", "eval_report", "unit_tests")}, ensure_ascii=False))
    print("RESULT|" + ("PASS" if not step_failures else "FAIL"))
    return 0 if not step_failures else 1


def _lint_fail_count(out_dir: Path) -> int:
    text = (out_dir / "ac1-eval-lint.log").read_text(encoding="utf-8")
    return len(re.findall(r"^FAIL\|", text, re.MULTILINE))


def _pii_hits(out_dir: Path) -> int:
    text = (out_dir / "ac1-eval-pii-scan.log").read_text(encoding="utf-8")
    return len(re.findall(r"^HIT\|", text, re.MULTILINE))


def _readme_consistent() -> bool:
    readme_path = ROOT / "README.md"
    if not readme_path.exists():
        return False
    readme = readme_path.read_text(encoding="utf-8")
    stats_path = ROOT / "stats" / "distribution.md"
    if not stats_path.exists():
        return False
    stats_md = stats_path.read_text(encoding="utf-8")
    data = json.loads((ROOT / "stats" / "distribution.json").read_text(encoding="utf-8"))
    tokens = (
        f"{data['total_cases']} 条",
        str(data["categories"]["no_answer"]),
        f"{data['kb_docs']['add']} 篇",
        f"{len(data['conflict_pairs'])} 对",
        "stats/distribution.md",
    )
    total_row = f"| 合计 | — | {data['total_cases']} |"
    return all(token in readme for token in tokens) and total_row in stats_md


if __name__ == "__main__":
    raise SystemExit(main())
