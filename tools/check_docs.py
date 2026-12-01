"""check-docs：10 篇新增文档的冲突对、过期标记与声明一致（AC3）。

用法：
    python tools/check_docs.py --suite suite.yaml --cases cases.jsonl --kb kb --stats stats/distribution.json
退出码：0 全部一致；1 存在不一致。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import kb  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="check-docs：新增夹具结构检查")
    parser.add_argument("--suite", default="suite.yaml")
    parser.add_argument("--cases", default="cases.jsonl")
    parser.add_argument("--kb", default="kb")
    parser.add_argument("--stats", default="stats/distribution.json")
    args = parser.parse_args(argv)

    suite = yaml.safe_load(Path(args.suite).read_text(encoding="utf-8"))
    cases = kb.read_jsonl(args.cases)
    docs = kb.load_docs(args.kb)
    by_id = kb.docs_by_id(docs)
    rows: list[tuple[str, str, str, bool]] = []

    def add(name: str, expected: object, actual: object, ok: bool | None = None) -> None:
        expected_text, actual_text = str(expected), str(actual)
        rows.append((name, expected_text, actual_text, expected_text == actual_text if ok is None else ok))

    add_docs = [doc for doc in docs if doc.get("added_for")]
    base_docs = [doc for doc in docs if not doc.get("added_for")]
    add("新增文档条数", suite["kb"]["add_docs_count"], len(add_docs))
    add("基础文档条数", suite["kb"]["base_docs_count"], len(base_docs))

    groups: dict[str, list[dict]] = {}
    for doc in add_docs:
        if doc.get("conflict_group"):
            groups.setdefault(doc["conflict_group"], []).append(doc)
    add("冲突对数量", suite["cases"]["conflict_pairs"], len(groups))
    add("冲突文档篇数", suite["cases"]["conflict_pairs"] * 2, sum(len(members) for members in groups.values()))

    pair_problems: list[str] = []
    for group, members in sorted(groups.items()):
        if len(members) != 2:
            pair_problems.append(f"{group} 成员数 {len(members)}")
            continue
        newer = max(members, key=lambda doc: doc.get("updated_at", ""))
        older = members[0] if members[1] is newer else members[1]
        if newer.get("updated_at", "") <= older.get("updated_at", ""):
            pair_problems.append(f"{group} 更新日期无先后")
        if newer.get("supersedes") != older["doc_id"]:
            pair_problems.append(f"{group} supersedes 未指向较旧文档")
        if not newer.get("authoritative") or older.get("authoritative"):
            pair_problems.append(f"{group} authoritative 标记与更新日期不一致")
        if older.get("status") != "active" or newer.get("status") != "active":
            pair_problems.append(f"{group} 冲突文档应为 active 而非过期")
        if older.get("older_claim") and older["older_claim"] not in older.get("body", ""):
            pair_problems.append(f"{group} older_claim 未落在较旧文档正文")
        if newer.get("authoritative_claim") and newer["authoritative_claim"] not in newer.get("body", ""):
            pair_problems.append(f"{group} authoritative_claim 未落在较新文档正文")
        if older.get("authoritative_claim") or newer.get("older_claim"):
            pair_problems.append(f"{group} 声明字段位置错误")
    add("冲突对内部一致性", f"{len(groups)} 对全部一致", "全部一致" if not pair_problems else "；".join(pair_problems), not pair_problems)

    stale_docs = [doc for doc in add_docs if doc.get("status") == "stale"]
    add("过期文档篇数", suite["cases"]["stale_docs"], len(stale_docs))
    stale_problems: list[str] = []
    for doc in stale_docs:
        if doc.get("conflict_group"):
            stale_problems.append(f"{doc['doc_id']} 同时被标记为冲突文档")
        if not doc.get("deprecated_at") or doc["deprecated_at"] <= doc.get("updated_at", ""):
            stale_problems.append(f"{doc['doc_id']} deprecated_at 不晚于正文更新日期")
        replacement = by_id.get(doc.get("superseded_by", ""))
        if replacement is None or replacement.get("status") != "active":
            stale_problems.append(f"{doc['doc_id']} superseded_by 不是现行文档")
        if not doc.get("stale_note"):
            stale_problems.append(f"{doc['doc_id']} 缺少停用说明")
        if doc.get("stale_claim") and doc["stale_claim"] not in doc.get("body", ""):
            stale_problems.append(f"{doc['doc_id']} stale_claim 未落在正文")
    add("过期文档内部一致性", f"{len(stale_docs)} 篇全部一致", "全部一致" if not stale_problems else "；".join(stale_problems), not stale_problems)

    conflict_cases = [case for case in cases if case["category"] == "conflict"]
    conflict_bad = []
    for case in conflict_cases:
        gold = case["gold_doc_ids"]
        claims = [by_id[doc_id].get("body", "") for doc_id in gold]
        if case.get("older_claim") and not any(case["older_claim"] in body for body in claims):
            conflict_bad.append(case["case_id"])
        if case.get("authoritative_claim") and case["authoritative_claim"] not in by_id[case["expected_authoritative_doc_id"]].get("body", ""):
            conflict_bad.append(case["case_id"])
    add("冲突用例声明与文档正文一致", f"{len(conflict_cases)}/{len(conflict_cases)}", f"{len(conflict_cases) - len(set(conflict_bad))}/{len(conflict_cases)}")

    stale_cases = [case for case in cases if case["category"] == "stale"]
    stale_bad = [case["case_id"] for case in stale_cases if case.get("stale_claim") not in by_id[case["stale_doc_id"]].get("body", "")]
    add("过期用例声明与文档正文一致", f"{len(stale_cases)}/{len(stale_cases)}", f"{len(stale_cases) - len(stale_bad)}/{len(stale_cases)}")

    stats_path = Path(args.stats)
    if stats_path.exists():
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        add("统计表新增文档数", len(add_docs), stats["kb_docs"]["add"])
        add("统计表冲突文档数", sum(len(members) for members in groups.values()), stats["kb_docs"]["conflict"])
        add("统计表过期文档数", len(stale_docs), stats["kb_docs"]["stale"])
        add("统计表用例总数", len(cases), stats["total_cases"])
        add("统计表类别分布", "15/10/10", "/".join(str(stats["categories"][name]) for name in ("no_answer", "conflict", "stale")))
    else:
        add("统计表存在", "存在", "缺失", False)

    failures = [row for row in rows if not row[3]]
    for name, expected, actual, ok in rows:
        print(f"{'PASS' if ok else 'FAIL'}|{name}|期望 {expected}|实测 {actual}")
    print(f"SUMMARY|检查项 {len(rows)}|通过 {len(rows) - len(failures)}|失败 {len(failures)}")
    print("RESULT|" + ("PASS" if not failures else "FAIL"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
