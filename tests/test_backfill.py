import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backfill


class BackfillTests(unittest.TestCase):
    def fixture(self, count=1):
        prompts = ''.join(f'<li id="prompt-p{i}">Question {i} &amp; qualifier<details>' for i in range(1, 8))
        index = ''.join(
            f'<section id="p{i}" data-answer-src="/answer-rosters/{i}.json" data-answer-count="{count}">'
            '<details data-tier="krillion" data-roster-count="1"></details></section>'
            for i in range(1, 8))
        return prompts, index

    def test_seven_prompts_and_scores_imported(self):
        prompts, index = self.fixture()
        def fetch(url):
            if "krilliongame.com" in url:
                return prompts
            if "/archive/" in url:
                return index
            return '{"answers":[["Gem","krillion",100]]}'
        with patch.object(backfill.update, "fetch", side_effect=fetch), patch.object(backfill.time, "sleep"):
            dive, source = backfill.archived_dive("2026-12-01")
        self.assertEqual(dive["n"], 139)
        self.assertEqual(len(dive["prompts"]), 7)
        self.assertEqual(dive["prompts"][0]["q"], "Question 1 & qualifier")
        self.assertEqual(dive["prompts"][0]["tiers"][0]["picks"], ["Gem"])
        self.assertEqual(len(source["rosters"]), 7)

    def test_mismatched_total_or_tier_rejected(self):
        for count, row in [(2, '["Gem","krillion",100]'), (1, '["Common","plankton",10]')]:
            prompts, index = self.fixture(count)
            with self.subTest(count=count, row=row), \
                    patch.object(backfill.update, "fetch", side_effect=[prompts, index, '{"answers":[' + row + ']}']), \
                    self.assertRaises(ValueError):
                backfill.archived_dive("2026-12-01")


if __name__ == "__main__":
    unittest.main()
