import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import director
import workspace


@patch.dict(os.environ, OPENROUTER_API_KEY="test-value")
class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(patch.object(director.prompt_studio, "http_json"))
        self.body = dict(duration=16, count=3, brief="Test", model="openai/example", confirm=True)
        self.plan = dict(script="Story", narration="Voice",
                         scenes=[dict(prompt="Shot", duration=99, id="bad", take="../bad")] * 3)
        self.reply(json.dumps(self.plan))

    def reply(self, text, finish="stop"):
        self.http.return_value = (200, {"choices": [{"message": {"content": text},
                                                     "finish_reason": finish}],
                                        "usage": {"cost": 0.02}})

    def test_confirm_and_timing(self):
        for changes in (dict(confirm=False), dict(duration=0), dict(duration=61),
                        dict(count=1), dict(count=9), dict(count=True), dict(brief=" ")):
            with self.assertRaises(ValueError):
                director.propose(dict(self.body, **changes))
        self.http.assert_not_called()

    def test_timing_and_quote(self):
        plan = director.propose(self.body)
        self.assertEqual([s["duration"] for s in plan["scenes"]], [6, 5, 5])
        self.assertEqual(plan["cost"], 0.02)
        self.assertAlmostEqual(plan["estimate"], sum(s["estimate"] for s in plan["scenes"]))
        self.assertNotIn("take", plan["scenes"][0])
        self.assertNotIn("id", plan["scenes"][0])
        self.http.assert_called_once()

    def test_bad_output_no_retry(self):
        for text in ("invalid", "{}", json.dumps(dict(self.plan, scenes=[]))):
            self.reply(text)
            with self.assertRaises(ValueError):
                director.propose(self.body)
        self.reply(json.dumps(self.plan), "length")
        with self.assertRaises(ValueError):
            director.propose(self.body)
        self.assertEqual(self.http.call_count, 4)

    def test_copy(self):
        plan = director.propose(self.body)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace.create(root, "brands", dict(id="demo", name="Test", color="#224466"))
            body = dict(id="new", brand="demo", name="New", duration=5, prompt="Shot")
            workspace.create(root, "jobs", body, proposal=plan)
            job = root / "jobs/new/job.json"
            original = job.read_bytes()
            data = json.loads(original)
            self.assertEqual(data["format"]["duration"], 16)
            self.assertEqual(data["voiceover"]["text"], "Voice")
            self.assertEqual(job.with_name("script.txt").read_text(), "Story")
            with self.assertRaises(ValueError):
                workspace.create(root, "jobs", body, proposal=plan)
            self.assertEqual(job.read_bytes(), original)
