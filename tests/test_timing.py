import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import app
import workspace


class TimingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.take = self.root / "sample.wav"

    def record(self, channels):
        with wave.open(str(self.take), "wb") as stream:
            stream.setparams((channels, 2, 16000, 0, "NONE", ""))
            stream.writeframes(bytes(20000 * channels * 2))

    def test_channels(self):
        for channels in (1, 2):
            self.record(channels)
            self.assertEqual(app.audio_seconds(self.take), 1.25)

    def test_unreadable(self):
        self.assertIsNone(app.audio_seconds(self.take))
        self.take.write_bytes(b"not audio")
        self.assertIsNone(app.audio_seconds(self.take))
        self.record(1)
        self.take.write_bytes(self.take.read_bytes()[:-2])
        self.assertIsNone(app.audio_seconds(self.take))

    def test_panel_reports_measured_duration(self):
        workspace.create(self.root, "brands", dict(id="sample", name="Test", color="#123456"))
        workspace.create(self.root, "jobs", dict(id="clip", name="Story", brand="sample",
                                                 duration=5, prompt="A ship"))
        job = self.root / "jobs/clip/job.json"
        (job.parent / "audio").mkdir()
        self.take = job.parent / "audio/voice.wav"
        self.record(2)
        with patch.object(app, "ROOT", self.root.resolve()), patch.object(app.ov, "load_local_env"):
            state = app.state_payload(job.resolve())
        self.assertEqual(state["takes"][0]["seconds"], 1.25)
