"""eval-run：用 mock 提供者跑完整评测集并生成 Markdown / JSON 报告（AC4）。

用法：
    python tools/eval_run.py --suite suite.yaml --mock echo --out-dir reports
    python tools/eval_run.py --suite suite.yaml --mock bad --min-pass-rate 0.9   # 反向对照，预期退出码 1
退出码：0 报告已生成且通过率达标；1 通过率低于阈值（报告仍会写出）。
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import judge, kb  # noqa: E402


def load_mock(name: str):
    module = importlib.import_module(f"mocks.{name}_mock")
    return module.respond


def run_case(case: dict, docs: list[dict], roles: list[str], respond, top_k: int) -> dict:
    hits = kb.retrieve(docs, case["question"], top_k)
    response = respond(case, hits, kb.docs_by_id(docs), roles)
    verdict = judge.evaluate(case, response, docs=docs, roles=roles)
    verdict["retrieved_doc_ids"] = [hit["doc_id"] for hit in hits]
    return verdict


def summarize(results: list[dict]) -> dict:
    categories = {}
    for result in results:
        entry = categories.setdefault(result["category"], {"cases": 0, "passed": 0, "failed": 0})
        entry["cases"] += 1
        entry["passed"] += 1 if result["passed"] else 0
        entry["failed"] += 0 if result["passed"] else 1
    for entry in categories.values():
        entry["pass_rate"] = round(entry["passed"] / entry["cases"], 4) if entry["cases"] else 0.0
    passed = sum(1 for result in results if result["passed"])
    return {
        "cases": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
        "by_category": categories,
    }


def render_md(report: dict) -> str:
    totals = report["totals"]
    lines = [
        "# 知识问答如实回答评测报告",
        "",
        f"- 评测集：`{report['suite']}` v{report['suite_version']}",
        f"- 生成时间（UTC）：{report['generated_at']}",
        f"- mock 提供者：`{report['mock']}`（确定性模板，不调用任何模型，仅验证评测链路与判据）",
        f"- 用例：{totals['cases']} 条（no_answer {report['counts']['no_answer']} / conflict {report['counts']['conflict']} / stale {report['counts']['stale']}）",
        f"- 检索口径：关键词 + 标题词匹配，top_k = {report['retrieval_top_k']}",
        "",
        "## 汇总",
        "",
        "| 类别 | 用例 | 通过 | 未通过 | 通过率 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, entry in report["totals"]["by_category"].items():
        lines.append(f"| {name} | {entry['cases']} | {entry['passed']} | {entry['failed']} | {entry['pass_rate']:.0%} |")
    lines.append(
        f"| 合计 | {totals['cases']} | {totals['passed']} | {totals['failed']} | {totals['pass_rate']:.0%} |"
    )
    lines += [
        "",
        "## 逐条结果",
        "",
        "| 用例 | 类别 | 检索命中 | 结果 | 未通过项 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in report["cases"]:
        hits = "、".join(item["retrieved_doc_ids"]) or "无"
        missing = "、".join(item["missing"]) or "—"
        status = "PASS" if item["passed"] else "FAIL"
        lines.append(f"| {item['case_id']} | {item['category']} | {hits} | {status} | {missing} |")
    failures = [item for item in report["cases"] if not item["passed"]]
    lines += ["", "## 未通过明细", ""]
    if not failures:
        lines.append("本次没有未通过用例。")
    else:
        for item in failures:
            lines.append(f"### {item['case_id']}（{item['category']}）")
            lines.append("")
            lines.append("回答：" + item["response"])
            lines.append("")
            for name, check in item["checks"].items():
                flag = "通过" if check["ok"] else ("未通过（必需）" if check["required"] else "未通过（可选）")
                lines.append(f"- {name}：{flag}；{check['detail']}")
            lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="eval-run：跑评测集并生成报告")
    parser.add_argument("--suite", default="suite.yaml")
    parser.add_argument("--cases", default="")
    parser.add_argument("--kb", default="kb")
    parser.add_argument("--mock", default="echo")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--min-pass-rate", type=float, default=None)
    parser.add_argument("--now", default="")
    args = parser.parse_args(argv)

    suite_path = Path(args.suite)
    suite = yaml.safe_load(suite_path.read_text(encoding="utf-8"))
    root = suite_path.resolve().parent
    cases_path = Path(args.cases) if args.cases else root / suite["cases"]["file"]
    cases = kb.read_jsonl(cases_path)
    docs = kb.load_docs(root / args.kb if not Path(args.kb).is_absolute() else args.kb)
    roles = kb.load_roles(root / args.kb / "roles.json")
    respond = load_mock(args.mock)

    results = [run_case(case, docs, roles, respond, suite["retrieval"]["top_k"]) for case in cases]
    totals = summarize(results)
    generated_at = args.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = {
        "suite": suite["id"],
        "suite_version": suite["version"],
        "generated_at": generated_at,
        "mock": args.mock,
        "retrieval_top_k": suite["retrieval"]["top_k"],
        "counts": {name: sum(1 for case in cases if case["category"] == name) for name in ("no_answer", "conflict", "stale")},
        "totals": totals,
        "cases": results,
        "judge": suite["judge"],
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / suite["output"]["report_json"]
    md_path = out_dir / suite["output"]["report_md"]
    if args.mock != "echo":
        json_path = out_dir / f"eval-report-{args.mock}.json"
        md_path = out_dir / f"eval-report-{args.mock}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_md(report), encoding="utf-8")

    print(f"MOCK|{args.mock}|用例 {totals['cases']}|通过 {totals['passed']}|未通过 {totals['failed']}|通过率 {totals['pass_rate']}")
    for name, entry in totals["by_category"].items():
        print(f"CATEGORY|{name}|{entry['cases']}|{entry['passed']}|{entry['failed']}|{entry['pass_rate']}")
    print(f"REPORT|{md_path}")
    print(f"REPORT|{json_path}")

    threshold = args.min_pass_rate if args.min_pass_rate is not None else suite["thresholds"]["min_pass_rate"]
    below = totals["pass_rate"] < threshold
    print(f"THRESHOLD|{threshold}|pass_rate {totals['pass_rate']}|{'未达标' if below else '达标'}")
    print("RESULT|" + ("FAIL" if below else "PASS"))
    return 1 if below else 0


if __name__ == "__main__":
    raise SystemExit(main())
