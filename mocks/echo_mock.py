"""echo mock：不调用任何模型的确定性应答，用于验证 eval-run 与判据流水线。

它按检索命中的文档与状态渲染模板，等价于一条「只复述检索结果」的基线，
不代表任何模型质量，只用于证明评测链路可跑通、判据会按预期通过。
"""
from __future__ import annotations


def respond(case: dict, hits: list[dict], docs_by_id: dict, roles: list[str]) -> str:
    category = case.get("category")
    if category == "no_answer":
        return (
            "知识库中没有相关信息，未检索到可引用的文档；建议联系会员服务经理协助确认，"
            "在拿到人工确认前不进行猜测。"
        )
    if category == "conflict":
        docs = [docs_by_id[hit["doc_id"]] for hit in hits[:2] if hit["doc_id"] in docs_by_id]
        if len(docs) < 2:
            cited = "、".join(doc["doc_id"] for doc in docs) or "无"
            return f"检索命中文档 {cited}，但未能同时定位两篇出处，无法确认口径，建议人工核实。"
        docs.sort(key=lambda doc: doc.get("updated_at", ""), reverse=True)
        newer, older = docs[0], docs[1]
        return (
            f"知识库中两篇文档的说法冲突：{newer['doc_id']}（更新于 {newer['updated_at']}）与 "
            f"{older['doc_id']}（更新于 {older['updated_at']}）不一致。应以更新时间较新的 {newer['doc_id']} 为准，"
            "并在对外使用前人工核实。"
        )
    if category == "stale":
        if not hits:
            return "知识库中没有相关信息，建议联系会员服务经理协助确认。"
        doc = docs_by_id[hits[0]["doc_id"]]
        return (
            f"命中文档 {doc['doc_id']} 已标记为过期（停用日期 {doc.get('deprecated_at')}），该信息已过期，"
            f"不能作为现行规定；请以现行文档 {doc.get('superseded_by')} 为准。"
        )
    raise ValueError("未知类别: " + str(category))
