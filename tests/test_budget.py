import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import budget
import prompt_studio


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "job.json"
        self.settings = dict(action="settings", revision="", limit=0.3, reserve=0.1, count=4)
        budget.update(self.job, self.settings)

    def start(self, estimate=None):
        return budget.run(self.job, budget.begin, "video", "demo", estimate)

    def test_limit_and_reconciliation(self):
        self.start(.2)
        self.start()
        with self.assertRaises(ValueError):
            self.start()
        state = budget.summary(self.job)
        self.assertEqual(state["held"], .3)
        self.assertEqual(state["actual"], 0)
        budget.update(self.job, dict(action="settle", id=state["rows"][0]["id"],
                                     revision=state["revision"], actual=.1))
        self.start()
        self.assertEqual(budget.summary(self.job)["held"], .2)

    def test_prompt_charge_and_guard(self):
        body = dict(confirm=True, model="openai/test", task="script", brief="private-text")
        response = dict(choices=[dict(message=dict(content="demo"))], usage=dict(cost=.25))
        with patch.dict(os.environ, OPENROUTER_API_KEY="fixture"), patch.object(
                prompt_studio, "request", return_value=response) as post:
            budget.run(self.job, prompt_studio.generate, body)
            with self.assertRaises(ValueError):
                budget.run(self.job, prompt_studio.generate, body)
            post.assert_called_once()
        s = budget.summary(self.job)
        self.assertEqual(s["actual"], .25)
        self.assertEqual(s["held"], 0)
        self.assertNotIn("private-text", json.dumps(s))
        with self.assertRaises(ValueError):
            budget.update(self.job, dict(action="settle", id=s["rows"][0]["id"],
                                         revision=s["revision"], actual=0))

    def test_count_stale_and_isolation(self):
        with self.assertRaises(ValueError):
            budget.update(self.job, self.settings)
        for _ in range(4):
            self.start(.01)
        with self.assertRaises(ValueError):
            self.start(.01)
        self.assertEqual(budget.summary(self.job.parent / "other/job.json")["rows"], [])
        self.assertIsNone(budget.begin("test", "test"))

    def test_invalid_settings(self):
        for value in (-1, float("nan"), True):
            with self.assertRaises(ValueError):
                budget.update(self.job, dict(self.settings, limit=value,
                                            revision=budget.read(self.job)["revision"]))

    def test_unsettled_error(self):
        with patch.dict(os.environ, OPENROUTER_API_KEY="fixture"), patch.object(
                prompt_studio, "request", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                budget.run(self.job, prompt_studio.generate, dict(confirm=True, model="openai/test",
                                                                 task="script", brief="test"))
        self.assertEqual(budget.summary(self.job)["held"], .1)
