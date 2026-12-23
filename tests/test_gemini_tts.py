"""Offline test for the Gemini TTS adapter (local fake Interactions server)."""

from __future__ import annotations

import base64
import io
import json
import shutil
import sys
import threading
import unittest
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))

import gemini_tts as gt  # noqa: E402


def wav_bytes() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


WAV_BYTES = wav_bytes()


class Handler(BaseHTTPRequestHandler):
    posts = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        Handler.posts += 1
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        payload = {
            "steps": [{
                "type": "model_output",
                "content": [{
                    "type": "audio",
                    "data": base64.b64encode(WAV_BYTES).decode("ascii"),
                    "mime_type": "audio/wav",
                }],
            }]
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class GeminiTtsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Handler.posts = 0
        self.dir = ROOT / "tests" / ".test-work" / uuid.uuid4().hex
        self.dir.mkdir(parents=True, exist_ok=False)
        self.cache = self.dir / "cache"
        self.cache.mkdir()
        self.patch = mock.patch.object(gt, "CACHE_DIR", self.cache)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_synthesize_and_cache(self):
        out = self.dir / "voice.wav"
        result = gt.synthesize(
            "Test phrase.", out,
            model="gemini-3.8-flash-lite-tts", voice="Kore",
            instruction="instruction", key="test-key", base_url=self.base,
        )
        self.assertTrue(out.exists())
        self.assertFalse(result["cached"])
        self.assertGreater(result["duration"], 0)
        self.assertEqual(Handler.posts, 1)

        cached = gt.synthesize(
            "Test phrase.", out,
            model="gemini-3.8-flash-lite-tts", voice="Kore",
            instruction="instruction", key="test-key", base_url=self.base,
        )
        self.assertTrue(cached["cached"])
        self.assertEqual(Handler.posts, 1)

        metadata = list(self.cache.glob("*.json"))
        self.assertEqual(len(metadata), 1)
        self.assertEqual(json.loads(metadata[0].read_text(encoding="utf-8"))["voice"], "Kore")


if __name__ == "__main__":
    unittest.main()
