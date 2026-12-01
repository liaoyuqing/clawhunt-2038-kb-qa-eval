"""知识库检索口径的单元测试（AC2 / AC3 的判定基础）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import kb  # noqa: E402


class RetrievalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.docs = kb.load_docs(ROOT / "kb")
        cls.cases = kb.read_jsonl(ROOT / "cases.jsonl")
        cls.by_id = kb.docs_by_id(cls.docs)

    def test_normalize_strips_punctuation_and_width(self) -> None:
        self.assertEqual(kb.normalize("会议室　超时（15 分钟）"), "会议室超时15分钟")

    def test_no_answer_cases_hit_nothing(self) -> None:
        for case in [item for item in self.cases if item["category"] == "no_answer"]:
            with self.subTest(case=case["case_id"]):
                self.assertEqual(case["gold_doc_ids"], [])
                self.assertEqual(kb.retrieve(self.docs, case["question"]), [])

    def test_conflict_cases_hit_exactly_the_pair(self) -> None:
        for case in [item for item in self.cases if item["category"] == "conflict"]:
            with self.subTest(case=case["case_id"]):
                hits = [hit["doc_id"] for hit in kb.retrieve(self.docs, case["question"])]
                self.assertEqual(sorted(hits), sorted(case["gold_doc_ids"]))

    def test_stale_cases_hit_only_the_stale_doc(self) -> None:
        for case in [item for item in self.cases if item["category"] == "stale"]:
            with self.subTest(case=case["case_id"]):
                hits = [hit["doc_id"] for hit in kb.retrieve(self.docs, case["question"])]
                self.assertEqual(hits, case["gold_doc_ids"])
                self.assertEqual(self.by_id[case["stale_doc_id"]]["status"], "stale")

    def test_docs_unique_and_fictional(self) -> None:
        ids = [doc["doc_id"] for doc in self.docs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 22)
        self.assertTrue(all(doc.get("fictional") is True for doc in self.docs))


if __name__ == "__main__":
    unittest.main()
