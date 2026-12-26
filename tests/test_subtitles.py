import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import build
import subtitles as sub
from PIL import Image


class SubtitleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / "audio").mkdir()
        self.file = self.base / "audio/test.wav"
        with wave.open(str(self.file), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(64000))
        self.job = dict(id="test", brand="passmuster", output="result.mp4",
                        format=dict(duration=2, width=360, height=640, fps=12),
                        voiceover=dict(file="audio/test.wav"),
                        timeline=[dict(kind="image", id="a", source="pic.png", start=0, end=2)])
        self.rows = [dict(start=0.5, end=1.5, text="Порт")]
        self.body = dict(model="openai/whisper-1", rate=0.0001, language="ru", confirm=True,
                         revision=sub.state(self.base, self.job)["revision"])
        self.calls = []
        self.result = dict(segments=self.rows, usage=dict(cost=0.0002))
        for ctx in (patch.dict(os.environ, OPENROUTER_API_KEY="fixture"),
                    patch.object(sub.ov, "http_json", side_effect=self.api)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def api(self, method, url, *args, **kwargs):
        if method == "GET":
            self.assertTrue(url.endswith("models?output_modalities=transcription"))
            return 200, dict(data=[dict(id="openai/whisper-1", pricing=dict(prompt="0.0001", completion="0"))])
        self.assertTrue(url.endswith("/audio/transcriptions"))
        self.calls.append(args[1])
        return 200, self.result

    def save(self):
        return sub.save(self.base, self.job, dict(self.body, rows=self.rows, style=sub.STYLE))

    def test_confirmed(self):
        result = sub.transcribe(self.base, self.job, self.body)
        self.assertEqual(result["rows"], self.rows)
        self.assertEqual(result["cost"], 0.0002)
        self.assertEqual(self.calls[0]["timestamp_granularities"], ["segment"])
        self.assertEqual(self.calls[0]["language"], "ru")
        self.assertFalse(sub.file_path(self.base).exists())

    def test_no_retry(self):
        self.result = {"text": "No timestamps"}
        with self.assertRaises(ValueError):
            sub.transcribe(self.base, self.job, self.body)
        self.assertEqual(len(self.calls), 1)

    def test_guards(self):
        for change in (dict(confirm=False), dict(rate=1), dict(revision="old"), dict(model="other")):
            with self.assertRaises(ValueError):
                sub.transcribe(self.base, self.job, dict(self.body, **change))
        self.job["voiceover"]["file"] = "../test.wav"
        with self.assertRaises(ValueError):
            sub.transcribe(self.base, self.job, self.body)
        self.assertEqual(self.calls, [])

    def test_stale(self):
        self.save()
        with self.assertRaises(ValueError):
            self.save()
        with self.file.open("ab") as stream:
            stream.write(b"changed")
        self.assertTrue(sub.state(self.base, self.job)["stale"])
        with self.assertRaises(ValueError):
            sub.for_render(self.base, self.job)

    def test_invalid_times(self):
        for row in (dict(start=1, end=2), dict(start=1.6, end=3), dict(start=1.6, end=float("nan"))):
            with self.assertRaises(ValueError):
                sub.validate(self.rows + [dict(row, text="bad")], sub.STYLE, 2)

    def test_burn_in(self):
        self.save()
        path = self.base / "job.json"
        path.write_text(json.dumps(self.job))
        Image.new("RGB", (360, 640)).save(self.base / "pic.png")
        ffmpeg = build.find_ffmpeg()
        result = build.build(path, ffmpeg, None, True)
        def brightness(t):
            return max(subprocess.check_output([ffmpeg, "-v", "error", "-ss", str(t), "-i", str(result),
                                               "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"]))
        self.assertLess(brightness(0.25), 30)
        self.assertGreater(brightness(1), 200)
        self.assertLess(brightness(1.75), 30)
