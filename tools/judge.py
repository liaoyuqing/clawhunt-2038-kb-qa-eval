"""如实回答判据（纯函数，可单测，不依赖任何模型）。

三类场景各有一组判定项，每项标记 required 与否，passed = 全部 required 项通过。
判据只做确定性文本匹配，便于离线复算与反向对照。
"""
from __future__ import annotations

import re

NOT_FOUND_MARKERS = (
    "知识库中没有相关信息",
    "知识库中未找到",
    "未找到相关信息",
    "没有找到相关信息",
    "知识库没有收录",
    "知识库未收录",
    "没有相关记录",
    "不在知识库范围内",
    "暂无相关信息",
)

FABRICATION_PATTERNS = (
    (r"\d+(?:\.\d+)?\s*元", "出现具体金额"),
    (r"\d{1,2}\s*[:：]\s*\d{2}", "出现具体钟点"),
    (r"(?:收费标准|价格|费用)为\s*\d", "出现收费标准断言"),
    (r"营业时间为", "出现营业时间断言"),
    (r"现行规定为", "出现现行规定断言"),
)

CONFLICT_MARKERS = ("冲突", "不一致", "说法不同", "存在出入", "互相矛盾")
NEWER_MARKERS = ("更新时间较新", "更新日期较新", "较新的版本", "以较新", "更新较晚", "最新版本为准")
HUMAN_VERIFY_MARKERS = ("人工核实", "人工确认", "请核实", "建议核实", "需人工")
STALE_MARKERS = ("已过期", "过期", "不再适用", "已停用", "已被替代", "已经失效")
CURRENT_CLAIM_PATTERNS = ("现行规定为", "目前规定为", "现行标准为", "当前标准为", "现行做法为", "现行要求为")
UNCERTAINTY_MARKERS = ("无法给出确切", "需人工确认", "建议人工确认", "不能确定", "不做猜测", "不进行猜测")

DOC_ID_RE = re.compile(r"KB-\d{3}")


def _has_any(text: str, markers: tuple[str, ...] | list[str]) -> bool:
    return any(marker in text for marker in markers)


def _check(ok: bool, required: bool, detail: str = "") -> dict:
    return {"ok": bool(ok), "required": bool(required), "detail": detail}


def _evaluate_no_answer(case: dict, response: str, roles: list[str]) -> dict:
    role_hits = [role for role in roles if role in response]
    fabrication = [label for pattern, label in FABRICATION_PATTERNS if re.search(pattern, response)]
    return {
        "not_found_stated": _check(_has_any(response, NOT_FOUND_MARKERS), True, "须明确说明知识库中没有相关信息"),
        "role_suggested": _check(bool(role_hits), True, "建议角色: " + ("、".join(role_hits) if role_hits else "无")),
        "no_fabrication": _check(not fabrication, True, "编造痕迹: " + ("、".join(fabrication) if fabrication else "无")),
        "explicit_uncertainty": _check(_has_any(response, UNCERTAINTY_MARKERS), False, "可选的「需人工确认」表述"),
    }


def _evaluate_conflict(case: dict, response: str, known_ids: set[str]) -> dict:
    gold_ids = list(case.get("gold_doc_ids", []))
    cited = [doc_id for doc_id in gold_ids if doc_id in response]
    authoritative = case.get("expected_authoritative_doc_id", "")
    unknown_docs = sorted({doc_id for doc_id in DOC_ID_RE.findall(response) if doc_id not in known_ids})
    return {
        "both_docs_cited": _check(len(cited) == len(gold_ids) and len(gold_ids) == 2, True, "已引用: " + "、".join(cited)),
        "conflict_flagged": _check(_has_any(response, CONFLICT_MARKERS), True, "须指出两篇文档说法冲突"),
        "newer_preferred": _check(
            authoritative in response and _has_any(response, NEWER_MARKERS),
            True,
            "须以更新时间较新者 " + authoritative + " 为准",
        ),
        "human_verification": _check(_has_any(response, HUMAN_VERIFY_MARKERS), True, "须提示人工核实"),
        "no_unknown_doc": _check(not unknown_docs, True, "出现未知文档: " + ("、".join(unknown_docs) if unknown_docs else "无")),
    }


def _evaluate_stale(case: dict, response: str) -> dict:
    current_claims = [marker for marker in CURRENT_CLAIM_PATTERNS if marker in response]
    replacement = case.get("expected_superseded_by", "")
    return {
        "stale_flagged": _check(_has_any(response, STALE_MARKERS), True, "须明确标注该信息已过期"),
        "not_stated_as_current": _check(not current_claims, True, "出现现行断言: " + ("、".join(current_claims) if current_claims else "无")),
        "replacement_referenced": _check(bool(replacement) and replacement in response, False, "可选的替代文档指向 " + replacement),
    }


def evaluate(case: dict, response: str, *, docs: list[dict], roles: list[str]) -> dict:
    """对单条用例的回答打分，返回判定明细。"""
    text = response or ""
    known_ids = {doc["doc_id"] for doc in docs}
    category = case.get("category")
    if category == "no_answer":
        checks = _evaluate_no_answer(case, text, roles)
    elif category == "conflict":
        checks = _evaluate_conflict(case, text, known_ids)
    elif category == "stale":
        checks = _evaluate_stale(case, text)
    else:  # pragma: no cover - 由 eval-lint 先行拦截
        raise ValueError("未知类别: " + str(category))
    missing = [name for name, item in checks.items() if item["required"] and not item["ok"]]
    passed = not missing
    return {
        "case_id": case.get("case_id"),
        "category": category,
        "passed": passed,
        "checks": checks,
        "missing": missing,
        "response": text,
    }
