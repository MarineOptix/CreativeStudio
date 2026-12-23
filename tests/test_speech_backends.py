import io
import json
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import providers as p


class SpeechBackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "job.json"
        self.data = {"voiceover": {"text": "Hi"}}
        self.body = dict(provider="openai", voice="nova", confirm=True, text="Hi")
        p.save(self.job, dict(p.DEFAULTS, speech="openai", voice="nova"))

    def test_incompatible_voice(self):
        with self.assertRaises(ValueError):
            p.save(self.job, dict(p.DEFAULTS, speech="openai"))
        with self.assertRaises(ValueError):
            p.preview(self.job, self.data, dict(self.body, provider="gemini"))

    @patch.dict(os.environ, OPENAI_API_KEY="test-value")
    @patch.object(p.backends.request, "urlopen")
    def test_wav(self, http):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 22050, 0, "NONE", ""))
            w.writeframes(bytes(200))
        http.return_value = io.BytesIO(buf.getvalue())
        out = p.preview(self.job, self.data, self.body)
        self.assertEqual(out.read_bytes(), buf.getvalue())
        req = http.call_args.args[0]
        self.assertEqual(json.loads(req.data)["voice"], "nova")
        self.assertEqual(json.loads(req.data)["response_format"], "wav")

    @patch.dict(os.environ, OPENAI_API_KEY="test-value")
    @patch.object(p.backends.request, "urlopen")
    def test_invalid_audio(self, http):
        http.return_value = io.BytesIO(b"invalid audio")
        with self.assertRaises(wave.Error):
            p.preview(self.job, self.data, self.body)
        self.assertFalse(list(self.job.parent.rglob("*.wav")))

    @patch.object(p.backends, "windows")
    @patch.object(p.backends.request, "urlopen")
    def test_windows_route(self, http, local):
        p.save(self.job, dict(p.DEFAULTS, speech="windows", voice="default"))
        local.side_effect = ValueError("No installed voices")
        with self.assertRaisesRegex(ValueError, "No installed voices"):
            p.preview(self.job, self.data, dict(self.body, provider="windows", voice="default"))
        http.assert_not_called()
        local.assert_called_once()
