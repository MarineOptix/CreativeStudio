"""Offline tests for the OpenRouter video adapter (local fake HTTP server)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import unittest
import uuid
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))

import openrouter_video as ov  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    state = {"polls": 0, "posts": 0, "content_calls": 0}

    def log_message(self, *args):
        pass

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        Handler.state["posts"] += 1
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self._json(202, {"id": "job-test", "generation_id": "gen-test",
                         "status": "pending"})

    def do_GET(self):
        if self.path == "/api/v1/videos/job-test/content":
            Handler.state["content_calls"] += 1
            data = b"fake-mp4-bytes"
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/api/v1/videos/job-test":
            Handler.state["polls"] += 1
            if Handler.state["polls"] < 2:
                self._json(200, {"id": "job-test", "status": "pending"})
            else:
                self._json(200, {
                    "id": "job-test",
                    "status": "completed",
                    "unsigned_urls": ["http://example.invalid/video.mp4"],
                    "usage": {"cost": 0.15},
                })
            return
        self._json(404, {"error": {"message": "not found"}})


class OpenRouterAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Handler.state.update({"polls": 0, "posts": 0, "content_calls": 0})
        # tempfile.mkdtemp creates directories that this sandbox cannot write
        # into; make the test work dir explicitly instead.
        self.dir = ROOT / "tests" / ".test-work" / uuid.uuid4().hex
        self.dir.mkdir(parents=True, exist_ok=False)
        self.plan_path = self.dir / "generation.json"
        self.plan_path.write_text(json.dumps({
            "model": "x-ai/grok-imagine-video-1.5-lite",
            "common_block": "Common block.",
            "defaults": {"resolution": "720p", "aspect_ratio": "9:16",
                         "generate_audio": False},
            "scenes": [{"id": "g1", "duration": 5, "prompt": "Scene prompt.",
                        "target": "generated/g1-{resolution}.mp4"}],
        }), encoding="utf-8")
        self.patch = mock.patch.multiple(
            ov,
            API_BASE=f"http://127.0.0.1:{self.port}/api/v1",
            MODELS_URL=f"http://127.0.0.1:{self.port}/api/v1/videos/models",
        )
        self.patch.start()
        self.sleep_patch = mock.patch.object(ov.time, "sleep", lambda *_: None)
        self.sleep_patch.start()

    def tearDown(self):
        self.sleep_patch.stop()
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_quote_does_not_call_network(self):
        with mock.patch.object(ov, "http_json", side_effect=AssertionError("network")):
            args = Namespace(plan=str(self.plan_path), live=False)
            self.assertEqual(ov.cmd_quote(args), 0)

    def test_refuses_without_confirmation(self):
        args = Namespace(plan=str(self.plan_path), scene="g1", resolution=None,
                         aspect_ratio=None, no_live_pricing=True, max_usd=0.20,
                         confirm=False, no_wait=False, poll_interval=0.1,
                         timeout=10.0)
        with mock.patch.dict(os.environ, {}, clear=False):
            self.assertEqual(ov.cmd_submit(args), 0)
        self.assertEqual(Handler.state["posts"], 0)

    def test_refuses_over_limit(self):
        args = Namespace(plan=str(self.plan_path), scene="g1", resolution=None,
                         aspect_ratio=None, no_live_pricing=True, max_usd=0.01,
                         confirm=True, no_wait=False, poll_interval=0.1,
                         timeout=10.0)
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
            self.assertEqual(ov.cmd_submit(args), 2)
        self.assertEqual(Handler.state["posts"], 0)

    def test_audio_scene_uses_self_contained_prompt(self):
        plan = {
            "model": "x-ai/grok-imagine-video-1.5-lite",
            "common_block": "Silent footage.",
            "scenes": [{
                "id": "g4", "duration": 10, "generate_audio": True,
                "prompt": "Audio prompt with a voice.",
            }],
        }
        scene = plan["scenes"][0]
        self.assertEqual(ov.full_prompt(plan, scene), "Audio prompt with a voice.")
        request = ov.build_request(plan, scene, "720p", "9:16", False)
        self.assertTrue(request["generate_audio"])

    def test_prompt_override_and_save(self):
        plan_path = self.dir / "prompt-plan.json"
        plan_path.write_text(json.dumps({
            "model": "x-ai/grok-imagine-video-1.5-lite",
            "common_block": "Common.",
            "defaults": {"resolution": "720p", "aspect_ratio": "9:16",
                         "generate_audio": False},
            "scenes": [{"id": "g1", "duration": 5, "prompt": "Base."}],
        }), encoding="utf-8")
        loaded = ov.load_plan(plan_path)
        self.assertEqual(ov.full_prompt(loaded, loaded["scenes"][0]), "Common. Base.")
        updated = ov.save_scene_prompt(plan_path, "g1", "My full prompt.")
        self.assertEqual(updated["scenes"][0]["prompt_override"], "My full prompt.")
        self.assertEqual(ov.full_prompt(updated, updated["scenes"][0]), "My full prompt.")
        cleared = ov.save_scene_prompt(plan_path, "g1", "")
        self.assertNotIn("prompt_override", cleared["scenes"][0])

    def test_submit_poll_download_records_cost(self):
        args = Namespace(plan=str(self.plan_path), scene="g1", resolution=None,
                         aspect_ratio=None, no_live_pricing=True, max_usd=0.20,
                         confirm=True, no_wait=False, poll_interval=0.1,
                         timeout=10.0)
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}):
            code = ov.cmd_submit(args)
        self.assertEqual(code, 0)
        self.assertEqual(Handler.state["posts"], 1)
        self.assertEqual(Handler.state["content_calls"], 1)
        output = self.dir / "generated" / "g1-720p.mp4"
        self.assertEqual(output.read_bytes(), b"fake-mp4-bytes")
        state_file = self.dir / "generation-log" / "job-test.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["usage"]["cost"], 0.15)
        ledger = self.dir / "generation-log" / "ledger.jsonl"
        self.assertIn("0.15", ledger.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
