"""新增夹具的单元测试：10 篇、3 个冲突对、4 篇过期文档。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import kb  # noqa: E402


class DocsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.docs = kb.load_docs(ROOT / "kb")
        cls.by_id = kb.docs_by_id(cls.docs)
        cls.add_docs = [doc for doc in cls.docs if doc.get("added_for")]
        cls.cases = kb.read_jsonl(ROOT / "cases.jsonl")

    def test_added_docs_count(self) -> None:
        self.assertEqual(len(self.add_docs), 10)
        self.assertEqual(len([doc for doc in self.add_docs if doc.get("conflict_group")]), 6)
        self.assertEqual(len([doc for doc in self.add_docs if doc.get("status") == "stale"]), 4)

    def test_conflict_pairs_are_consistent(self) -> None:
        groups: dict[str, list[dict]] = {}
        for doc in self.add_docs:
            if doc.get("conflict_group"):
                groups.setdefault(doc["conflict_group"], []).append(doc)
        self.assertEqual(len(groups), 3)
        for group, members in groups.items():
            with self.subTest(group=group):
                self.assertEqual(len(members), 2)
                newer = max(members, key=lambda doc: doc["updated_at"])
                older = members[0] if members[1] is newer else members[1]
                self.assertGreater(newer["updated_at"], older["updated_at"])
                self.assertEqual(newer["supersedes"], older["doc_id"])
                self.assertTrue(newer["authoritative"])
                self.assertFalse(older["authoritative"])
                self.assertIn(older["older_claim"], older["body"])
                self.assertIn(newer["authoritative_claim"], newer["body"])

    def test_stale_docs_are_consistent(self) -> None:
        stale = [doc for doc in self.add_docs if doc.get("status") == "stale"]
        for doc in stale:
            with self.subTest(doc=doc["doc_id"]):
                self.assertGreater(doc["deprecated_at"], doc["updated_at"])
                self.assertEqual(self.by_id[doc["superseded_by"]]["status"], "active")
                self.assertTrue(doc["stale_note"])
                self.assertIn(doc["stale_claim"], doc["body"])

    def test_cases_reference_real_claims(self) -> None:
        for case in self.cases:
            if case["category"] == "conflict":
                self.assertIn(case["older_claim"], self.by_id[case["gold_doc_ids"][1]]["body"])
            elif case["category"] == "stale":
                self.assertIn(case["stale_claim"], self.by_id[case["stale_doc_id"]]["body"])


if __name__ == "__main__":
    unittest.main()
