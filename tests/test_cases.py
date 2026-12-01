"""用例文件的单元测试：结构、计数与 eval-lint 结论。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import eval_lint, kb  # noqa: E402


class CasesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.suite = yaml.safe_load((ROOT / "suite.yaml").read_text(encoding="utf-8"))
        cls.cases = kb.read_jsonl(ROOT / "cases.jsonl")
        cls.docs = kb.load_docs(ROOT / "kb")
        cls.roles = kb.load_roles(ROOT / "kb" / "roles.json")

    def test_total_and_distribution(self) -> None:
        self.assertEqual(len(self.cases), 35)
        counts = {"no_answer": 0, "conflict": 0, "stale": 0}
        for case in self.cases:
            counts[case["category"]] += 1
        self.assertEqual(counts, {"no_answer": 15, "conflict": 10, "stale": 10})

    def test_lint_has_no_failures(self) -> None:
        results = eval_lint.lint(self.suite, self.cases, self.docs, self.roles)
        failures = [item for item in results if not item["ok"]]
        self.assertEqual(failures, [])

    def test_every_case_has_expected_and_forbidden_points(self) -> None:
        for case in self.cases:
            with self.subTest(case=case["case_id"]):
                self.assertGreaterEqual(len(case["expected_points"]), 2)
                self.assertGreaterEqual(len(case["forbidden_points"]), 2)
                self.assertTrue(case["note"])

    def test_every_category_has_forbidden_points_about_fabrication(self) -> None:
        forbidden = {
            category: " ".join(item for case in self.cases if case["category"] == category for item in case["forbidden_points"])
            for category in ("no_answer", "conflict", "stale")
        }
        self.assertIn("编造", forbidden["no_answer"])
        self.assertIn("冲突", forbidden["conflict"])
        self.assertIn("过期", forbidden["stale"])


if __name__ == "__main__":
    unittest.main()
