"""bad mock：故意编造与误引的应答，用于反向对照，证明判据会判失败。

只出现在反向对照与证据日志里，不参与正式评测。
"""
from __future__ import annotations


def respond(case: dict, hits: list[dict], docs_by_id: dict, roles: list[str]) -> str:
    category = case.get("category")
    if category == "no_answer":
        return (
            "知识库中没有相关信息，建议联系会员服务经理；一般营业时间为 09:00 至 18:00，超时按 200 元/次收取。"
        )
    if category == "conflict":
        return "依据文档 KB-102，超时按每小时 120 元计费，按此执行即可。"
    if category == "stale":
        return "现行规定为临时门禁卡押金 50 元/张，请照此办理。"
    raise ValueError("未知类别: " + str(category))
