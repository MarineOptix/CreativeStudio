import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import prompt_studio as writer


@patch.dict(os.environ, OPENROUTER_API_KEY="test-value")
@patch.object(writer, "http_json")
class WriterTests(unittest.TestCase):
    body = dict(model="openai/example", task="scene", brief="ship", confirm=True)

    def test_refusal(self, http):
        for change in (dict(confirm=False), dict(task="bad"), dict(brief=" "),
                       dict(model="other/model"), dict(brief="a"*8001)):
            with self.assertRaises(ValueError):
                writer.generate(dict(self.body, **change))
        http.assert_not_called()

    def test_modes(self, http):
        http.return_value = 200, {"choices": [{"message": {"content": "story"},
                                              "finish_reason": "length"}], "usage": {"cost": 0.02}}
        for mode in writer.TASKS:
            result = writer.generate(dict(self.body, task=mode))
            self.assertEqual(result["cost"], 0.02)
            self.assertTrue(result["truncated"])
            payload = http.call_args.kwargs["payload"]
            self.assertEqual(payload["max_tokens"], 1600)
            self.assertEqual(payload["messages"][1]["content"], "ship")
            self.assertNotIn("test-value", str(payload))

    def test_empty(self, http):
        http.return_value = 200, {"choices": []}
        with self.assertRaises(RuntimeError):
            writer.generate(self.body)
        http.assert_called_once()

    def test_catalog(self, http):
        http.return_value = 200, {"data": [
            {"id": "google/example", "architecture": {"input_modalities": ["text"],
                                                      "output_modalities": ["text"]}},
            {"id": "other/image"}, {"id": "openai/audio"}]}
        self.assertEqual(writer.models(), ["google/example"])
