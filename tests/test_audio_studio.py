import base64
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import audio_studio as audio
from PIL import Image


class AudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "job.json"
        self.job = dict(id="test", brand="passmuster", output="output.mp4",
                        format=dict(duration=2, width=96, height=160, fps=24),
                        timeline=[dict(id="pic", kind="image", source="pic.png", start=0, end=2)])
        self.ffmpeg = audio.build.find_ffmpeg()
        self.wav = subprocess.check_output([self.ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                                            "sine=frequency=550:duration=0.25", "-f", "wav", "pipe:1"])
        key = audio.import_file(self.base, dict(name="test.wav", data=base64.b64encode(self.wav).decode()))
        self.track = dict(id=key, volume=60, start=0.5, fade=0.1, loop=True)
        self.mix = dict(voice=100, tracks=[self.track])
        self.rev = audio.read_mix(self.base)[1]

    def act(self, mode):
        return audio.action(self.path, self.job, dict(action=mode, mix=self.mix, revision=self.rev))

    def check_audio(self, data):
        samples = subprocess.check_output([self.ffmpeg, "-v", "error", "-i", "pipe:0",
                                           "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"], input=data)
        self.assertAlmostEqual(len(samples) / 16000, 2, delta=0.12)
        self.assertLess(max(abs(n) for n in memoryview(samples[:4800]).cast("h")), 30)
        self.assertGreater(max(abs(n) for n in memoryview(samples[20000:26000]).cast("h")), 300)

    def test_preview_and_render(self):
        self.check_audio(self.act("preview"))
        self.assertEqual(audio.read_mix(self.base)[0], audio.DEFAULT)
        self.act("save")
        self.assertEqual(audio.read_mix(self.base)[0], self.mix)
        with self.assertRaises(ValueError):
            self.act("save")
        self.path.write_text(json.dumps(self.job))
        Image.new("RGB", (96, 160)).save(self.base / "pic.png")
        result = audio.build.build(self.path, self.ffmpeg, None, True)
        self.check_audio(result.read_bytes())

    def test_invalid_tracks(self):
        for change in (dict(id="../test"), dict(volume=-1), dict(volume=float("nan")),
                       dict(start=2), dict(loop="yes"), dict(fade=12)):
            self.mix["tracks"] = [dict(self.track, **change)]
            with self.assertRaises(ValueError):
                self.act("save")
        self.assertEqual(audio.read_mix(self.base)[0], audio.DEFAULT)

    def test_voice_and_layers(self):
        (self.base / "voice.wav").write_bytes(self.wav)
        self.job.update(voiceover=dict(file="voice.wav"), audio_fade_out=0.2)
        self.mix["tracks"].append(dict(self.track, start=1, loop=False))
        self.mix["voice"] = 0
        self.check_audio(self.act("preview"))
        self.mix["tracks"] = []
        self.assertTrue(self.act("preview"))

    def test_seed_layer(self):
        def fake(path, body, layer):
            self.assertTrue(layer)
            file = path.parent / "audio" / "test.wav"
            file.write_bytes(self.wav)
            file.with_suffix(".json").write_text("{}")
            return file
        with patch.object(audio.voice_studio, "synthesize", side_effect=fake) as generate:
            key = audio.action(self.path, self.job, dict(action="generate", model=audio.SEED, text="Wind"))
            self.assertIn(key, [item["id"] for item in audio.assets(self.base)])
            with self.assertRaises(ValueError):
                audio.action(self.path, self.job, dict(action="generate", model="unknown"))
            generate.assert_called_once()

    def test_mp3_import(self):
        mp3 = subprocess.check_output([self.ffmpeg, "-v", "error", "-i", "pipe:0",
                                       "-f", "mp3", "pipe:1"], input=self.wav)
        key = audio.import_file(self.base, dict(name="test.mp3", data=base64.b64encode(mp3).decode()))
        with wave.open(str(audio.directory(self.base) / (key + ".wav"))) as wav:
            self.assertEqual(wav.getparams()[:3], (2, 2, 48000))
