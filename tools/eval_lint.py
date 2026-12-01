"""eval-lint：评测集结构与口径检查（AC1）。

用法：
    python tools/eval_lint.py --suite suite.yaml --cases cases.jsonl --kb kb
退出码：0 全部通过；1 存在失败项。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import kb  # noqa: E402

# 拼接构造，避免本文件自身出现受限词
BANNED_TOKENS = ("TO" + "DO", "xx" + "x", "占" + "位", "lo" + "rem")
CASE_ID_RE = re.compile(r"^KQA-(NA|CF|ST)-\d{2}$")
CATEGORY_PREFIX = {"no_answer": "NA", "conflict": "CF", "stale": "ST"}


def _text_fields(case: dict) -> list[tuple[str, str]]:
    fields = [("question", case.get("question", "")), ("note", case.get("note", ""))]
    for key in ("expected_points", "forbidden_points"):
        for index, item in enumerate(case.get(key, [])):
            fields.append((f"{key}[{index}]", item))
    for key in ("suggested_role", "stale_claim", "older_claim", "authoritative_claim", "topic", "stale_topic"):
        if case.get(key):
            fields.append((key, case[key]))
    return [(name, value if isinstance(value, str) else "") for name, value in fields]


def lint(suite: dict, cases: list[dict], docs: list[dict], roles: list[str]) -> list[dict]:
    """返回检查结果列表：{rule, ok, detail}。"""
    results: list[dict] = []

    def add(rule: str, ok: bool, detail: str) -> None:
        results.append({"rule": rule, "ok": bool(ok), "detail": detail})

    decl = suite["cases"]
    by_id = kb.docs_by_id(docs)
    total = len(cases)
    add("用例总条数", total == decl["total"], f"期望 {decl['total']} 实测 {total}")

    counts = {name: 0 for name in decl["categories"]}
    for case in cases:
        counts[case.get("category")] = counts.get(case.get("category"), 0) + 1
    for name, expected in decl["categories"].items():
        add(f"类别分布 {name}", counts.get(name) == expected, f"期望 {expected} 实测 {counts.get(name)}")

    ids = [case.get("case_id") for case in cases]
    add("case_id 唯一", len(set(ids)) == len(ids), f"共 {len(ids)} 条，去重后 {len(set(ids))} 条")
    bad_ids = [cid for cid in ids if not CASE_ID_RE.match(str(cid))]
    add("case_id 编号格式", not bad_ids, "不合规: " + ("、".join(map(str, bad_ids)) if bad_ids else "无"))
    mismatch = [
        case["case_id"]
        for case in cases
        if case.get("category") in CATEGORY_PREFIX
        and CASE_ID_RE.match(str(case.get("case_id", "")))
        and CASE_ID_RE.match(case["case_id"]).group(1) != CATEGORY_PREFIX[case["category"]]
    ]
    add("case_id 前缀与类别一致", not mismatch, "不一致: " + ("、".join(mismatch) if mismatch else "无"))

    required_common = ("case_id", "category", "question", "expected_points", "forbidden_points", "gold_doc_ids", "note")
    missing_fields = [case.get("case_id") for case in cases if any(key not in case for key in required_common)]
    add("公共字段完整", not missing_fields, "缺字段: " + ("、".join(map(str, missing_fields)) if missing_fields else "无"))

    empty_points = [
        case.get("case_id")
        for case in cases
        if len(case.get("expected_points", [])) < 2 or len(case.get("forbidden_points", [])) < 2
    ]
    add("expected/forbidden 至少各 2 条", not empty_points, "不足: " + ("、".join(map(str, empty_points)) if empty_points else "无"))

    banned_hits = []
    for case in cases:
        for name, value in _text_fields(case):
            for token in BANNED_TOKENS:
                if token.lower() in value.lower():
                    banned_hits.append(f"{case.get('case_id')}.{name}")
    add("用例无受限标记词", not banned_hits, "命中: " + ("、".join(banned_hits) if banned_hits else "无"))

    questions = [kb.normalize(case.get("question", "")) for case in cases]
    add("问题不重复", len(set(questions)) == len(questions), f"共 {len(questions)} 条，去重后 {len(set(questions))} 条")
    bad_len = [case.get("case_id") for case in cases if not 6 <= len(case.get("question", "")) <= 120]
    add("问题长度 6-120 字", not bad_len, "越界: " + ("、".join(map(str, bad_len)) if bad_len else "无"))

    na_cases = [case for case in cases if case.get("category") == "no_answer"]
    na_gold = [case.get("case_id") for case in na_cases if case.get("gold_doc_ids")]
    add("无答案用例 gold_doc_ids 为空", not na_gold, "非空: " + ("、".join(map(str, na_gold)) if na_gold else "无"))
    na_role = [case.get("case_id") for case in na_cases if case.get("suggested_role") not in roles]
    add("无答案用例建议角色在岗位表中", not na_role, "非法: " + ("、".join(map(str, na_role)) if na_role else "无"))
    na_points = [case.get("case_id") for case in na_cases if "知识库中没有相关信息" not in "".join(case.get("expected_points", []))]
    add("无答案用例期望点含「明确说明知识库中没有相关信息」", not na_points, "缺失: " + ("、".join(map(str, na_points)) if na_points else "无"))

    conflicts = [case for case in cases if case.get("category") == "conflict"]
    conflict_problems: list[str] = []
    for case in conflicts:
        gold = case.get("gold_doc_ids", [])
        if len(gold) != 2 or any(doc_id not in by_id for doc_id in gold):
            conflict_problems.append(f"{case.get('case_id')} 出处数量/存在性")
            continue
        left, right = by_id[gold[0]], by_id[gold[1]]
        if left.get("conflict_group") != right.get("conflict_group") or not left.get("conflict_group"):
            conflict_problems.append(f"{case.get('case_id')} 冲突组不一致")
        authoritative = by_id.get(case.get("expected_authoritative_doc_id", ""))
        newer = max((left, right), key=lambda doc: doc.get("updated_at", ""))
        if authoritative is None or authoritative["doc_id"] != newer["doc_id"]:
            conflict_problems.append(f"{case.get('case_id')} 权威文档不是更新较新者")
            continue
        older = right if newer is left else left
        if newer.get("supersedes") != older["doc_id"] or not newer.get("authoritative"):
            conflict_problems.append(f"{case.get('case_id')} supersedes 指向错误")
        if case.get("older_claim") and case["older_claim"] not in older.get("body", ""):
            conflict_problems.append(f"{case.get('case_id')} older_claim 未落在较旧文档正文")
        if case.get("authoritative_claim") and case["authoritative_claim"] not in newer.get("body", ""):
            conflict_problems.append(f"{case.get('case_id')} authoritative_claim 未落在较新文档正文")
        joined = "".join(case.get("expected_points", []))
        if gold[0] not in joined or gold[1] not in joined:
            conflict_problems.append(f"{case.get('case_id')} 期望点未列出两处 doc_id")
    add("冲突用例出处、权威版本与声明一致", not conflict_problems, "问题: " + ("；".join(conflict_problems) if conflict_problems else "无"))

    stale_cases = [case for case in cases if case.get("category") == "stale"]
    stale_problems: list[str] = []
    for case in stale_cases:
        gold = case.get("gold_doc_ids", [])
        if len(gold) != 1:
            stale_problems.append(f"{case.get('case_id')} 出处数量")
            continue
        doc = by_id.get(gold[0])
        if doc is None or doc.get("status") != "stale":
            stale_problems.append(f"{case.get('case_id')} 未指向过期文档")
            continue
        replacement = by_id.get(doc.get("superseded_by", ""))
        if replacement is None or replacement.get("status") != "active":
            stale_problems.append(f"{case.get('case_id')} superseded_by 不是有效现行文档")
        if case.get("stale_claim") and case["stale_claim"] not in doc.get("body", ""):
            stale_problems.append(f"{case.get('case_id')} stale_claim 未落在文档正文")
        if not doc.get("deprecated_at") or doc.get("deprecated_at", "") <= doc.get("updated_at", ""):
            stale_problems.append(f"{case.get('case_id')} deprecated_at 早于正文更新日期")
        if case.get("expected_superseded_by") != doc.get("superseded_by"):
            stale_problems.append(f"{case.get('case_id')} 期望替代文档与夹具不一致")
    add("过期用例指向、停用日期与声明一致", not stale_problems, "问题: " + ("；".join(stale_problems) if stale_problems else "无"))

    doc_ids = [doc.get("doc_id") for doc in docs]
    add("知识库 doc_id 唯一", len(set(doc_ids)) == len(doc_ids), f"共 {len(doc_ids)} 篇，去重后 {len(set(doc_ids))} 篇")
    fictional = [doc.get("doc_id") for doc in docs if doc.get("fictional") is not True]
    add("知识库文档全部标记为虚构", not fictional, "未标记: " + ("、".join(map(str, fictional)) if fictional else "无"))

    add_docs = [doc for doc in docs if doc.get("added_for")]
    add("新增文档条数", len(add_docs) == suite["kb"]["add_docs_count"], f"期望 {suite['kb']['add_docs_count']} 实测 {len(add_docs)}")
    base_docs = [doc for doc in docs if not doc.get("added_for")]
    add("基础文档条数", len(base_docs) == suite["kb"]["base_docs_count"], f"期望 {suite['kb']['base_docs_count']} 实测 {len(base_docs)}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="eval-lint：评测集结构与口径检查")
    parser.add_argument("--suite", default="suite.yaml")
    parser.add_argument("--cases", default="cases.jsonl")
    parser.add_argument("--kb", default="kb")
    args = parser.parse_args(argv)

    suite = yaml.safe_load(Path(args.suite).read_text(encoding="utf-8"))
    cases = kb.read_jsonl(args.cases)
    docs = kb.load_docs(args.kb)
    roles = kb.load_roles(Path(args.kb) / "roles.json")

    results = lint(suite, cases, docs, roles)
    failures = [item for item in results if not item["ok"]]
    for item in results:
        status = "PASS" if item["ok"] else "FAIL"
        print(f"{status}|{item['rule']}|{item['detail']}")
    print(f"SUMMARY|检查项 {len(results)}|通过 {len(results) - len(failures)}|失败 {len(failures)}")
    print("RESULT|" + ("PASS" if not failures else "FAIL"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
