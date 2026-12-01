"""分布统计表的单元测试：磁盘统计必须与数据现算一致。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import eval_stats, kb  # noqa: E402


class StatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.suite = yaml.safe_load((ROOT / "suite.yaml").read_text(encoding="utf-8"))
        cls.cases = kb.read_jsonl(ROOT / "cases.jsonl")
        cls.docs = kb.load_docs(ROOT / "kb")
        cls.roles = kb.load_roles(ROOT / "kb" / "roles.json")

    def test_disk_stats_match_computation(self) -> None:
        computed = eval_stats.compute(self.suite, self.cases, self.docs, self.roles)
        on_disk = json.loads((ROOT / "stats" / "distribution.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, computed)

    def test_rendered_markdown_matches_disk(self) -> None:
        computed = eval_stats.compute(self.suite, self.cases, self.docs, self.roles)
        rendered = eval_stats.render_md(computed) + "\n"
        self.assertEqual((ROOT / "stats" / "distribution.md").read_text(encoding="utf-8"), rendered)


if __name__ == "__main__":
    unittest.main()
