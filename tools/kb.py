"""知识库夹具加载与关键词检索（纯函数，无第三方依赖）。

检索口径（README 与 suite.yaml 同步说明）：
1. 文档的 keywords 字段是检索入口，问题文本命中任一关键词即视为命中（权重 2）；
2. 文档标题按「与 / 和 / 括号 / 顿号」切分后长度 >= 3 的片段作为标题词（权重 1）；
3. 只做确定性字符串包含匹配，不做同义词扩展，保证离线可复算。
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

_SPLIT_RE = re.compile(r"[\s\u3000-\u303f\uff01-\uff60!-/:-@\[-\x60{-~]+")
_TITLE_SPLIT_RE = re.compile(r"[与和（）()·/、!！?？:：]+")


def normalize(text: object) -> str:
    """全角转半角、去标点与空白、转小写，供关键词包含匹配使用。"""
    value = unicodedata.normalize("NFKC", str(text or ""))
    return _SPLIT_RE.sub("", value).lower()


def read_jsonl(path: object) -> list[dict]:
    """读取 JSONL，出错时带文件名与行号抛出。"""
    file_path = Path(path)
    rows: list[dict] = []
    with file_path.open("r", encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:  # pragma: no cover - 数据损坏路径
                raise ValueError(f"{file_path.name}:{lineno} JSON 解析失败: {exc}") from exc
    return rows


def load_docs(kb_dir: object) -> list[dict]:
    """加载基础夹具与新增夹具（base_docs.jsonl + add_docs.jsonl）。"""
    kb_path = Path(kb_dir)
    docs = read_jsonl(kb_path / "base_docs.jsonl") + read_jsonl(kb_path / "add_docs.jsonl")
    return docs


def load_roles(path: object) -> list[str]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return [item["role"] for item in payload["roles"]]


def title_terms(doc: dict) -> list[str]:
    terms = [normalize(part) for part in _TITLE_SPLIT_RE.split(str(doc.get("title", "")))]
    return [term for term in terms if len(term) >= 3]


def score_doc(doc: dict, question: str) -> int:
    """返回文档对问题的命中分：关键词 2 分/个，标题词 1 分/个。"""
    question_text = normalize(question)
    score = 0
    for keyword in doc.get("keywords", []):
        token = normalize(keyword)
        if token and token in question_text:
            score += 2
    for term in title_terms(doc):
        if term in question_text:
            score += 1
    return score


def retrieve(docs: list[dict], question: str, top_k: int = 3) -> list[dict]:
    """按命中分倒序返回命中文档，命中分相同按 doc_id 升序。"""
    scored = [(score_doc(doc, question), doc) for doc in docs]
    hits = [(score, doc) for score, doc in scored if score > 0]
    hits.sort(key=lambda item: (-item[0], item[1]["doc_id"]))
    return [
        {"doc_id": doc["doc_id"], "score": score, "title": doc.get("title", "")}
        for score, doc in hits[:top_k]
    ]


def docs_by_id(docs: list[dict]) -> dict[str, dict]:
    return {doc["doc_id"]: doc for doc in docs}
