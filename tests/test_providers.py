import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import providers as p


class ProviderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "job.json"
        self.data = {"voiceover": {"text": "Test"}}
        self.payload = dict(text="Test", confirm=True, voice="Kore")

    def test_isolation_and_secret_exclusion(self):
        other = self.job.parent / "other" / "job.json"
        with patch.dict(os.environ, GEMINI_API_KEY="test-value"):
            p.save(self.job, dict(p.DEFAULTS, voice="Puck"))
            self.assertEqual(p.read(self.job)["voice"], "Puck")
            self.assertEqual(p.read(other)["voice"], "Kore")
            self.assertNotIn("test-value", json.dumps(p.describe(self.job)))
            self.assertNotIn("test-value", self.job.with_name("providers.local.json").read_text())

    def test_reject_invalid_settings(self):
        for bad in (dict(video="other"), dict(p.DEFAULTS, speech="invalid"),
                    dict(p.DEFAULTS, key="unexpected")):
            with self.assertRaises(ValueError):
                p.save(self.job, bad)

    def test_video_gate(self):
        self.job.with_name("generation.json").touch()
        with patch.object(p.video, "load_plan", return_value={"model": "unpriced"}) as load:
            with self.assertRaises(ValueError):
                p.video_plan(self.job)
            p.save(self.job, dict(p.DEFAULTS, video="off"))
            with self.assertRaises(ValueError):
                p.video_plan(self.job)
            self.assertEqual(load.call_count, 1)

    @patch.object(p.speech, "synthesize")
    def test_speech_gate(self, synth):
        for change in (dict(confirm=False), dict(text="changed"), dict(voice="Puck")):
            with self.assertRaises(ValueError):
                p.preview(self.job, self.data, dict(self.payload, **change))
        p.save(self.job, dict(p.DEFAULTS, speech="off"))
        with self.assertRaises(ValueError):
            p.preview(self.job, self.data, self.payload)
        synth.assert_not_called()

    @patch.dict(os.environ, GEMINI_API_KEY="test-value")
    @patch.object(p.speech, "synthesize")
    def test_preview_keeps_original(self, synth):
        p.save(self.job, dict(p.DEFAULTS, voice="Puck"))
        out = p.preview(self.job, self.data, dict(self.payload, voice="Puck"))
        self.assertEqual(out.parent, self.job.parent / "audio")
        self.assertTrue(out.name.startswith("preview-"))
        self.assertEqual(synth.call_args.kwargs["voice"], "Puck")
        self.assertEqual(synth.call_args.args, ("Test", out))
