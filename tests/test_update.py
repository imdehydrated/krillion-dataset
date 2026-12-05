import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "update", Path(__file__).resolve().parents[1] / "scripts" / "update.py")
update = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update)


def page(total="2 answer records"):
    block = (
        '<h2><span class="answer-num">1.</span> Name a thing</h2>'
        f'<p>{total}</p><div class="answer-tier">'
        '<h3>One in a Krillion <span class="tier-count">(2)</span></h3>'
        '<ul class="answer-list"><li>Route 100 &amp; beyond <span class="score">100</span></li>'
        '<li>Last answer <span class="score">100</span></li></ul></div>')
    return block * 7


class ParserTests(unittest.TestCase):
    def test_current_and_legacy_totals_and_last_answer(self):
        for total in ("2 answer records", "2 valid answers"):
            with self.subTest(total=total):
                dive = update.parse_page(page(total), "2026-07-16")
                self.assertEqual(dive["n"], 1)
                self.assertEqual(dive["prompts"][0]["accepted"], 2)
                self.assertEqual(dive["prompts"][0]["tiers"][0]["picks"],
                                 ["Route 100 & beyond", "Last answer"])

    def test_invalid_pages_rejected(self):
        for source in ("", page().replace("(2)", "(3)"), page("unknown total"),
                       page().replace('<span class="score">100</span>', ''),
                       page().split("</div>", 1)[0] + "</div>"):
            with self.subTest(source=source[:80]), self.assertRaises(ValueError):
                update.parse_page(source, "2026-07-16")


class UpdateTests(unittest.TestCase):
    def run_update(self, archive, daily, force=True):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            json_path, csv_path = root / "dives.json", root / "answers.csv"
            old = [{"date": "2026-07-16", "sentinel": "keep me"}]
            original = json.dumps(old)
            json_path.write_text(original, encoding="utf-8")
            csv_path.write_text("keep csv", encoding="utf-8")
            def fetch(url):
                return archive if url.endswith("/krillion-answers/") else daily
            with patch.multiple(update, DATA=root, JSON_PATH=json_path, CSV_PATH=csv_path), \
                    patch.object(update, "fetch", side_effect=fetch), \
                    patch.object(update.time, "sleep"), \
                    patch.object(update.sys, "argv", ["update.py"] + (["--force"] if force else [])):
                if not archive or not daily:
                    with self.assertRaises((ValueError, RuntimeError)):
                        update.update_mirror()
                    self.assertEqual(json_path.read_text(encoding="utf-8"), original)
                    self.assertEqual(csv_path.read_text(encoding="utf-8"), "keep csv")
                else:
                    update.update_mirror()
                    result = json.loads(json_path.read_text(encoding="utf-8"))
                    self.assertEqual(len(result), 1)
                    self.assertEqual(result[0]["prompts"][0]["accepted"], 2)
                    self.assertIn("Last answer", csv_path.read_text(encoding="utf-8"))

    def test_empty_archive_preserves_data(self):
        self.run_update("", page())

    def test_failed_force_preserves_data(self):
        self.run_update("/krillion-answers/2026-07-16/", "")

    def test_force_replaces_existing_date(self):
        self.run_update("/krillion-answers/2026-07-16/", page())


class OfficialTests(unittest.TestCase):
    def test_action_discovery_uses_answer_action_not_summary(self):
        js = ('s=(0,a.createServerReference)("' + 'a' * 41 + '",a.callServer,void 0,a.findSourceMapURL,"getDailyResultSummary"),'
              'r=(0,a.createServerReference)("' + 'b' * 41 + '",a.callServer,void 0,a.findSourceMapURL,"renderDailyAnswerRound");')
        with patch.object(update, "fetch", side_effect=lambda url:
                          '<script src="/_next/static/test.js"></script>' if url.endswith('/') else js):
            self.assertEqual(update.discover_daily_action(), 'b' * 41)

    def test_answer_stream_references_and_text_records(self):
        text = "Long answer with Unicode: \u00e9".encode("utf-8")
        answers = [{"answer": "$3", "displayAnswer": "$undefined", "tier": "krillion", "score": 100}]
        raw = (b'0:{"a":"$@1"}\n1:' + json.dumps(["$", "$L2", None, {"answers": answers}]).encode()
               + b'\n3:T' + format(len(text), 'x').encode() + b',' + text)
        result = update.parse_daily_answers(raw)
        self.assertEqual(result[0]["answer"], text.decode())
        self.assertIsNone(result[0]["displayAnswer"])
        prompt = update.official_prompt("Question", result)
        self.assertEqual(prompt["accepted"], 1)
        self.assertEqual(prompt["tiers"][0]["picks"], [text.decode()])

    def test_unavailable_answer_stream_rejected(self):
        with self.assertRaises(ValueError):
            update.parse_daily_answers(b'0:{"a":"$@1"}\n1:null\n')

    def test_tier_totals_and_sample_limit(self):
        answers = [{"answer": str(i), "tier": "deepcut", "score": 85} for i in range(15)]
        prompt = update.official_prompt("Question", answers)
        self.assertEqual(prompt["accepted"], 15)
        self.assertEqual(prompt["tiers"][0]["count"], 15)
        self.assertEqual(len(prompt["tiers"][0]["picks"]), 10)
        answers[0]["score"] = 10
        with self.assertRaises(ValueError):
            update.official_prompt("Question", answers)

    def test_failed_daily_fetch_keeps_answer_files(self):
        today = {"date": "2026-12-04", "dayNumber": 142,
                 "prompts": [{"id": f"p{i}", "text": f"Question {i}"} for i in range(1, 8)]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            jp, cp = root / "dives.json", root / "answers.csv"
            jp.write_text("[]", encoding="utf-8")
            cp.write_text("original", encoding="utf-8")
            with patch.multiple(update, DATA=root, JSON_PATH=jp, CSV_PATH=cp), \
                    patch.object(update, "official_json", return_value=today), \
                    patch.object(update, "discover_daily_action", return_value="action"), \
                    patch.object(update, "fetch_daily_answers", side_effect=ValueError("unavailable")):
                with self.assertRaises(ValueError):
                    update.update_official()
            self.assertEqual(jp.read_text(encoding="utf-8"), "[]")
            self.assertEqual(cp.read_text(encoding="utf-8"), "original")


if __name__ == "__main__":
    unittest.main()
