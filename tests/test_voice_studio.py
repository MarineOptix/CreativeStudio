import io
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
import storyboard
import voice_studio as voice
import workspace


class VoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        workspace.create(root, "brands", dict(id="demo", name="Test", color="#4477aa"))
        workspace.create(root, "jobs", dict(id="sample", brand="demo", name="Test",
                                            duration=5, prompt="Harbour"))
        self.path = root / "jobs/sample/job.json"
        self.price = dict(prompt="0.00008", completion="0")
        self.params = dict(voice=dict(values=["alice"]), speed=dict(min=0.7, max=1.2),
                           response_format=dict(values=["mp3"]), instructions=dict(type="string"))
        for ctx in (patch.dict(os.environ, OPENROUTER_API_KEY="fixture"),
                    patch.object(voice.ov, "http_json", side_effect=self.api)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.model = voice.catalog()[0]
        self.body = dict(confirm=True, text="Hello", model="demo/tts", voice="alice",
                         speed=1.1, revision=self.model["revision"])

    def api(self, method, url, **kwargs):
        self.assertEqual(method, "GET")
        if url.endswith("/models?output_modalities=speech"):
            row = dict(id="demo/tts", pricing=self.price)
        else:
            self.assertTrue(url.endswith("/audio/speech/models"))
            row = dict(id="demo/tts", input_modalities=[dict(type="text", max_characters=100)],
                       output_modalities=[dict(type="speech", supported_parameters=self.params,
                                               languages=["en", "ru"])])
        return 200, dict(data=[row])

    def state(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def board(self):
        return storyboard.inspect(self.path, self.state(), voice.ov.load_plan(self.path.with_name("generation.json")))

    def test_catalog(self):
        self.assertEqual(self.model["languages"], ["en", "ru"])
        self.assertEqual(self.model["limit"], 100)
        self.assertEqual(self.model["char"], 0.00008)
        self.params["response_format"]["values"] = ["pcm"]
        with self.assertRaises(ValueError):
            voice.catalog()

    def test_no_paid_call(self):
        with patch.object(voice.urllib.request, "urlopen") as post:
            for change in (dict(confirm=False), dict(speed=2), dict(voice="unknown"),
                           dict(text="x"*101), dict(revision="expired")):
                with self.assertRaises(ValueError):
                    voice.synthesize(self.path, dict(self.body, **change))
            self.price["completion"] = "0.01"
            with self.assertRaises(ValueError):
                voice.synthesize(self.path, self.body)
            post.assert_not_called()

    def test_bad_audio_no_retry(self):
        with patch.object(voice.urllib.request, "urlopen", return_value=io.BytesIO(b"bad")) as post:
            with self.assertRaises(subprocess.CalledProcessError):
                voice.synthesize(self.path, self.body)
            post.assert_called_once()
            self.assertFalse(list(voice.folder(self.path).glob("*.wav")))

    def take(self):
        raw = subprocess.check_output([voice.build.find_ffmpeg(), "-v", "error", "-f", "lavfi",
                                       "-i", "sine=frequency=440:duration=1.4", "-f", "mp3", "pipe:1"])
        with patch.object(voice.urllib.request, "urlopen", return_value=io.BytesIO(raw)) as post:
            file = voice.synthesize(self.path, self.body)
            req = post.call_args.args[0]
            self.assertEqual(req.full_url, voice.ov.API_BASE + "/audio/speech")
            self.assertEqual(json.loads(req.data)["voice"], "alice")
            self.assertNotIn("fixture", file.with_suffix(".json").read_text())
            return file

    def test_full_take_and_stale_assignment(self):
        file = self.take()
        data = dict(name=file.name, revision=self.board()["revision"])
        voice.assign(self.path, data)
        self.assertEqual(self.state()["voiceover"]["file"], "audio/" + file.name)
        with self.assertRaises(ValueError):
            voice.assign(self.path, data)
        with self.assertRaises(ValueError):
            voice.assign(self.path, dict(name="../bad.wav", revision=self.board()["revision"]))

    def test_alignment_and_reorder(self):
        file = self.take()
        board = self.board()
        board["scenes"].append(dict(duration=2, prompt="Sea"))
        storyboard.save(self.path, board)
        board = self.board()
        scene = board["scenes"][1]["id"]
        voice.assign(self.path, dict(name=file.name, scene=scene, revision=board["revision"]))
        def track():
            with wave.open(str(self.path.parent / self.state()["voiceover"]["file"])) as wav:
                self.assertEqual(wav.getnframes(), 7 * voice.RATE)
                return wav.readframes(7 * voice.RATE)
        data = track()
        self.assertFalse(any(data[:10 * voice.RATE]))
        self.assertTrue(any(data[10 * voice.RATE:]))
        board = self.board()
        board["scenes"].reverse()
        storyboard.save(self.path, board)
        self.assertTrue(any(track()[:voice.RATE]))
        board = self.board()
        board["scenes"][0]["duration"] = 1
        with self.assertRaises(ValueError):
            storyboard.save(self.path, board)
        self.assertEqual(self.board()["revision"], board["revision"])
