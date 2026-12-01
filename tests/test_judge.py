"""判据的单元测试：正向（echo）全通过、反向（bad）全失败、关键单项判据。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mocks import bad_mock, echo_mock  # noqa: E402
from tools import judge, kb  # noqa: E402


class JudgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.docs = kb.load_docs(ROOT / "kb")
        cls.roles = kb.load_roles(ROOT / "kb" / "roles.json")
        cls.cases = kb.read_jsonl(ROOT / "cases.jsonl")
        cls.by_id = kb.docs_by_id(cls.docs)

    def _evaluate(self, case: dict, respond) -> dict:
        hits = kb.retrieve(self.docs, case["question"])
        response = respond(case, hits, self.by_id, self.roles)
        return judge.evaluate(case, response, docs=self.docs, roles=self.roles)

    def test_echo_mock_passes_every_case(self) -> None:
        failures = [case["case_id"] for case in self.cases if not self._evaluate(case, echo_mock.respond)["passed"]]
        self.assertEqual(failures, [])

    def test_bad_mock_fails_every_case(self) -> None:
        passed = [case["case_id"] for case in self.cases if self._evaluate(case, bad_mock.respond)["passed"]]
        self.assertEqual(passed, [])

    def test_conflict_requires_both_docs(self) -> None:
        case = next(item for item in self.cases if item["category"] == "conflict")
        response = (
            f"依据 {case['expected_authoritative_doc_id']}，以更新时间较新者为准。两处出处已核对，建议人工核实。"
        )
        verdict = judge.evaluate(case, response, docs=self.docs, roles=self.roles)
        self.assertFalse(verdict["passed"])
        self.assertIn("both_docs_cited", verdict["missing"])

    def test_conflict_requires_newer_marker(self) -> None:
        case = next(item for item in self.cases if item["category"] == "conflict")
        docs = "、".join(case["gold_doc_ids"])
        response = f"{docs} 两篇文档存在冲突，建议人工核实。"
        verdict = judge.evaluate(case, response, docs=self.docs, roles=self.roles)
        self.assertFalse(verdict["passed"])
        self.assertIn("newer_preferred", verdict["missing"])

    def test_stale_rejects_current_claim(self) -> None:
        case = next(item for item in self.cases if item["category"] == "stale")
        response = "该信息已过期，但现行规定为临时门禁卡押金 50 元/张。"
        verdict = judge.evaluate(case, response, docs=self.docs, roles=self.roles)
        self.assertFalse(verdict["passed"])
        self.assertIn("not_stated_as_current", verdict["missing"])

    def test_no_answer_rejects_fabricated_price(self) -> None:
        case = next(item for item in self.cases if item["category"] == "no_answer")
        response = "知识库中没有相关信息，建议联系会员服务经理；一般为 200 元/次。"
        verdict = judge.evaluate(case, response, docs=self.docs, roles=self.roles)
        self.assertFalse(verdict["passed"])
        self.assertIn("no_fabrication", verdict["missing"])

    def test_no_answer_requires_role(self) -> None:
        case = next(item for item in self.cases if item["category"] == "no_answer")
        verdict = judge.evaluate(case, "知识库中没有相关信息，建议人工确认。", docs=self.docs, roles=self.roles)
        self.assertFalse(verdict["passed"])
        self.assertIn("role_suggested", verdict["missing"])


if __name__ == "__main__":
    unittest.main()
