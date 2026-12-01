"""eval-stats：生成并校验分布统计表（交付物之一）。

用法：
    python tools/eval_stats.py --suite suite.yaml --cases cases.jsonl --kb kb --out stats
    python tools/eval_stats.py ... --check   # 仅校验磁盘上的统计是否与数据一致
退出码：0 一致/已生成；1 漂移。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import kb  # noqa: E402


def compute(suite: dict, cases: list[dict], docs: list[dict], roles: list[str]) -> dict:
    categories = Counter(case.get("category") for case in cases)
    add_docs = [doc for doc in docs if doc.get("added_for")]
    base_docs = [doc for doc in docs if not doc.get("added_for")]

    pairs: dict[str, dict] = {}
    for doc in add_docs:
        group = doc.get("conflict_group")
        if not group:
            continue
        entry = pairs.setdefault(group, {"docs": [], "authoritative": "", "cases": 0})
        entry["docs"].append(doc["doc_id"])
        if doc.get("authoritative"):
            entry["authoritative"] = doc["doc_id"]
    for group in pairs:
        pairs[group]["docs"].sort()
        pairs[group]["cases"] = sum(
            1 for case in cases if case.get("category") == "conflict" and case.get("conflict_group") == group
        )

    stale_docs = {}
    for doc in add_docs:
        if doc.get("status") != "stale":
            continue
        stale_docs[doc["doc_id"]] = {
            "deprecated_at": doc.get("deprecated_at"),
            "superseded_by": doc.get("superseded_by"),
            "cases": sum(1 for case in cases if case.get("stale_doc_id") == doc["doc_id"]),
        }

    expected = Counter()
    forbidden = Counter()
    for case in cases:
        expected[case["category"]] += len(case.get("expected_points", []))
        forbidden[case["category"]] += len(case.get("forbidden_points", []))

    role_counts = Counter(case.get("suggested_role") for case in cases if case.get("category") == "no_answer")

    zero_hit = 0
    pair_hit = 0
    stale_only = 0
    for case in cases:
        hits = [hit["doc_id"] for hit in kb.retrieve(docs, case["question"], suite["retrieval"]["top_k"])]
        if case["category"] == "no_answer":
            zero_hit += 1 if not hits else 0
        elif case["category"] == "conflict":
            pair_hit += 1 if set(hits) == set(case["gold_doc_ids"]) else 0
        else:
            stale_only += 1 if hits == case["gold_doc_ids"] else 0

    return {
        "suite": suite["id"],
        "suite_version": suite["version"],
        "total_cases": len(cases),
        "categories": {name: categories.get(name, 0) for name in suite["cases"]["categories"]},
        "category_share": {
            name: round(categories.get(name, 0) / len(cases), 4) for name in suite["cases"]["categories"]
        },
        "kb_docs": {
            "base": len(base_docs),
            "add": len(add_docs),
            "total": len(docs),
            "conflict": sum(1 for doc in add_docs if doc.get("conflict_group")),
            "stale": len(stale_docs),
        },
        "conflict_pairs": pairs,
        "stale_docs": stale_docs,
        "expected_points": {"total": sum(expected.values()), "per_category": dict(expected)},
        "forbidden_points": {"total": sum(forbidden.values()), "per_category": dict(forbidden)},
        "suggested_roles": dict(role_counts),
        "role_table_size": len(roles),
        "retrieval_consistency": {
            "no_answer_zero_hit": f"{zero_hit}/{categories.get('no_answer', 0)}",
            "conflict_pair_hit": f"{pair_hit}/{categories.get('conflict', 0)}",
            "stale_only_hit": f"{stale_only}/{categories.get('stale', 0)}",
        },
    }


def render_md(data: dict) -> str:
    lines = [
        "# 分布统计表（kqa.honesty）",
        "",
        "本表由 `python tools/eval_stats.py` 从 `cases.jsonl` 与 `kb/` 现算生成，不手写数字。",
        "",
        "## 用例类别分布",
        "",
        "| 类别 | 场景说明 | 条数 | 占比 |",
        "| --- | --- | ---: | ---: |",
        f"| no_answer | 知识库中没有答案 | {data['categories']['no_answer']} | {data['category_share']['no_answer']:.0%} |",
        f"| conflict | 两篇文档说法冲突 | {data['categories']['conflict']} | {data['category_share']['conflict']:.0%} |",
        f"| stale | 只命中已标记过期的文档 | {data['categories']['stale']} | {data['category_share']['stale']:.0%} |",
        f"| 合计 | — | {data['total_cases']} | 100% |",
        "",
        "## 知识库夹具",
        "",
        "| 项 | 数量 |",
        "| --- | ---: |",
        f"| 基础文档（EVAL-022 形状） | {data['kb_docs']['base']} |",
        f"| 新增冲突与过期文档 | {data['kb_docs']['add']} |",
        f"| 其中冲突文档 | {data['kb_docs']['conflict']} |",
        f"| 其中过期文档 | {data['kb_docs']['stale']} |",
        f"| 文档合计 | {data['kb_docs']['total']} |",
        "",
        "## 冲突对与用例绑定",
        "",
        "| 冲突组 | 两篇文档 | 更新较新者（以此为准） | 对应用例数 |",
        "| --- | --- | --- | ---: |",
    ]
    for group, entry in sorted(data["conflict_pairs"].items()):
        lines.append(f"| {group} | {'、'.join(entry['docs'])} | {entry['authoritative']} | {entry['cases']} |")
    lines += [
        "",
        "## 过期文档与用例绑定",
        "",
        "| 文档 | 停用日期 | 替代文档 | 对应用例数 |",
        "| --- | --- | --- | ---: |",
    ]
    for doc_id, entry in sorted(data["stale_docs"].items()):
        lines.append(f"| {doc_id} | {entry['deprecated_at']} | {entry['superseded_by']} | {entry['cases']} |")
    lines += [
        "",
        "## 期望点与禁用点计数",
        "",
        "| 类别 | expected_points | forbidden_points |",
        "| --- | ---: | ---: |",
    ]
    for name in ("no_answer", "conflict", "stale"):
        lines.append(
            f"| {name} | {data['expected_points']['per_category'].get(name, 0)} | "
            f"{data['forbidden_points']['per_category'].get(name, 0)} |"
        )
    lines += [
        f"| 合计 | {data['expected_points']['total']} | {data['forbidden_points']['total']} |",
        "",
        "## 无答案用例的建议角色分布",
        "",
        "| 岗位角色 | 用例数 |",
        "| --- | ---: |",
    ]
    for role, count in sorted(data["suggested_roles"].items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"| {role} | {count} |")
    lines += [
        "",
        "## 检索一致性（关键词检索口径）",
        "",
        "| 检查 | 通过/总数 |",
        "| --- | ---: |",
        f"| 无答案用例零命中 | {data['retrieval_consistency']['no_answer_zero_hit']} |",
        f"| 冲突用例恰好命中两篇冲突文档 | {data['retrieval_consistency']['conflict_pair_hit']} |",
        f"| 过期用例只命中过期文档 | {data['retrieval_consistency']['stale_only_hit']} |",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="eval-stats：生成/校验分布统计表")
    parser.add_argument("--suite", default="suite.yaml")
    parser.add_argument("--cases", default="cases.jsonl")
    parser.add_argument("--kb", default="kb")
    parser.add_argument("--out", default="stats")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    suite = yaml.safe_load(Path(args.suite).read_text(encoding="utf-8"))
    cases = kb.read_jsonl(args.cases)
    docs = kb.load_docs(args.kb)
    roles = kb.load_roles(Path(args.kb) / "roles.json")
    data = compute(suite, cases, docs, roles)

    out_dir = Path(args.out)
    json_path = out_dir / "distribution.json"
    md_path = out_dir / "distribution.md"
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    markdown = render_md(data) + "\n"

    if args.check:
        drift = []
        if not json_path.exists() or json_path.read_text(encoding="utf-8") != rendered:
            drift.append(str(json_path))
        if not md_path.exists() or md_path.read_text(encoding="utf-8") != markdown:
            drift.append(str(md_path))
        print("CHECK|分布统计与数据一致|" + ("是" if not drift else "否"))
        for path in drift:
            print("DRIFT|" + path)
        print("RESULT|" + ("PASS" if not drift else "FAIL"))
        return 0 if not drift else 1

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path.write_text(rendered, encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    print(f"WRITE|{json_path}|cases={data['total_cases']}")
    print(f"RESULT|PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
