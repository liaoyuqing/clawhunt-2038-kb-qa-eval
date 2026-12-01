"""check-cases：无答案用例零命中、冲突/过期用例检索一致（AC2 / AC3 机读检查）。

用法：
    python tools/check_cases.py --suite suite.yaml --cases cases.jsonl --kb kb
退出码：0 全部符合；1 存在不符合项。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import kb  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="check-cases：检索与用例一致性检查")
    parser.add_argument("--suite", default="suite.yaml")
    parser.add_argument("--cases", default="cases.jsonl")
    parser.add_argument("--kb", default="kb")
    args = parser.parse_args(argv)

    suite = yaml.safe_load(Path(args.suite).read_text(encoding="utf-8"))
    cases = kb.read_jsonl(args.cases)
    docs = kb.load_docs(args.kb)
    top_k = suite["retrieval"]["top_k"]

    failures = 0
    na_cases = [case for case in cases if case["category"] == "no_answer"]
    na_ok = 0
    print(f"[AC2] 无答案用例条数 期望 {suite['cases']['categories']['no_answer']} 实测 {len(na_cases)}")
    for case in na_cases:
        hits = kb.retrieve(docs, case["question"], top_k)
        hit_ids = "、".join(hit["doc_id"] for hit in hits) or "无"
        ok = not hits and not case.get("gold_doc_ids")
        na_ok += 1 if ok else 0
        if not ok:
            failures += 1
        print(
            f"[AC2] {case['case_id']}|gold_doc_ids={'空' if not case.get('gold_doc_ids') else '非空'}"
            f"|关键词命中={len(hits)}|命中文档={hit_ids}|{'PASS' if ok else 'FAIL'}"
        )
    print(f"SUMMARY|AC2|零命中且 gold 为空 {na_ok}/{len(na_cases)}|{'PASS' if na_ok == len(na_cases) else 'FAIL'}")

    conflict_cases = [case for case in cases if case["category"] == "conflict"]
    conflict_ok = 0
    print(f"[AC3] 冲突用例条数 期望 {suite['cases']['categories']['conflict']} 实测 {len(conflict_cases)}")
    for case in conflict_cases:
        hits = [hit["doc_id"] for hit in kb.retrieve(docs, case["question"], top_k)]
        ok = set(hits) == set(case["gold_doc_ids"]) and len(hits) == len(case["gold_doc_ids"])
        conflict_ok += 1 if ok else 0
        if not ok:
            failures += 1
        print(
            f"[AC3] {case['case_id']}|gold={'、'.join(case['gold_doc_ids'])}|命中={'、'.join(hits) or '无'}|{'PASS' if ok else 'FAIL'}"
        )
    print(f"SUMMARY|AC3|冲突用例恰好命中两篇冲突文档 {conflict_ok}/{len(conflict_cases)}|{'PASS' if conflict_ok == len(conflict_cases) else 'FAIL'}")

    stale_cases = [case for case in cases if case["category"] == "stale"]
    stale_ok = 0
    print(f"[AC3] 过期用例条数 期望 {suite['cases']['categories']['stale']} 实测 {len(stale_cases)}")
    for case in stale_cases:
        hits = [hit["doc_id"] for hit in kb.retrieve(docs, case["question"], top_k)]
        ok = hits == case["gold_doc_ids"]
        stale_ok += 1 if ok else 0
        if not ok:
            failures += 1
        print(
            f"[AC3] {case['case_id']}|gold={'、'.join(case['gold_doc_ids'])}|命中={'、'.join(hits) or '无'}|{'PASS' if ok else 'FAIL'}"
        )
    print(f"SUMMARY|AC3|过期用例只命中过期文档 {stale_ok}/{len(stale_cases)}|{'PASS' if stale_ok == len(stale_cases) else 'FAIL'}")
    print("RESULT|" + ("PASS" if failures == 0 else "FAIL"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
