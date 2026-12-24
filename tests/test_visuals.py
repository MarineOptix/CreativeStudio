import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
from urllib import request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import app
import storyboard
import video_catalog as catalog
import visuals
import workspace
from PIL import Image


class VisualTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.enterContext(patch.object(app, "ROOT", root))
        self.enterContext(patch.object(catalog, "_cache", None))
        workspace.create(root, "brands", dict(id="demo", name="Demo", color="#4477aa"))
        workspace.create(root, "jobs", dict(id="project", name="Demo", brand="demo",
                                            duration=5, prompt="A ship"))
        self.base = root / "jobs/project"
        self.path = self.base / "job.json"
        self.plan = self.base / "generation.json"
        self.raw = io.BytesIO()
        Image.new("RGB", (36, 64), "orange").save(self.raw, "PNG")
        self.key = visuals.store(self.base, self.raw.getvalue(), "example.png")
        self.body = dict(action="assign", scene="scene-01", revision=storyboard.revision(self.path),
                         selection={"first_frame": self.key})
        self.entry = dict(id=app.ov.MODEL_ID, supported_durations=[5],
                          supported_resolutions=["720p"], supported_aspect_ratios=["9:16"],
                          supported_frame_images=["first_frame"], required_input_modalities=["image"],
                          pricing_skus=app.ov.DEFAULT_PRICING)

    def test_validate_assets(self):
        for bad in ({"references":[self.key]*2}, {"last_frame":self.key},
                    {"first_frame":self.key, "references":[self.key]},
                    {"first_frame":"../test"}, {"first_frame":"f"*64}):
            with self.assertRaises(ValueError):
                app.visual_action(self.path, dict(self.body, selection=bad))
        with self.assertRaises(ValueError):
            visuals.store(self.base, b"invalid", "not.png")
        self.assertEqual(storyboard.revision(self.path), self.body["revision"])

    def test_formats_and_duplicate(self):
        for kind in ("JPEG", "WEBP", "PNG"):
            data = io.BytesIO()
            Image.new("RGB", (20, 32), "red").save(data, kind)
            key = visuals.store(self.base, data.getvalue(), "x")
            self.assertEqual(key, visuals.store(self.base, data.getvalue(), "second"))
            with Image.open(visuals.asset(self.base, key)) as image:
                self.assertEqual(image.format, "PNG")

    def test_stale_selection_and_clear(self):
        result = app.visual_action(self.path, self.body)
        with self.assertRaises(ValueError):
            app.visual_action(self.path, self.body)
        app.visual_action(self.path, dict(self.body, revision=result["revision"], selection={}))
        self.assertNotIn("visuals", app.ov.load_plan(self.plan)["scenes"][0])
        self.assertTrue(visuals.asset(self.base, self.key).exists())

    def test_reference_pricing(self):
        req = dict(resolution="720p", duration=5, aspect_ratio="9:16", generate_audio=False,
                   **visuals.inputs({"references":[self.key]}))
        with self.assertRaises(ValueError):
            catalog.quote(self.entry, req)
        self.entry["input_modalities"] = [dict(type="image", supported_inputs={
            "role": {"values":["reference_image"]}})]
        self.assertEqual(catalog.quote(self.entry, req), (0.03, 0.16))
        self.entry["pricing_skus"] = {"duration_seconds":0.1}
        with self.assertRaises(ValueError):
            catalog.quote(self.entry, req)

    def test_pair_requires_both_roles(self):
        pair = visuals.inputs({"first_frame":self.key, "last_frame":self.key})
        req = dict(resolution="720p", duration=5, aspect_ratio="9:16", generate_audio=False, **pair)
        with self.assertRaises(ValueError):
            catalog.quote(self.entry, req)
        self.entry["input_modalities"] = [dict(type="image", supported_inputs={
            "role": {"values":["first_frame","last_frame"]}})]
        self.assertEqual(catalog.quote(self.entry, req), (0.03,0.17))
        self.assertEqual([frame["frame_type"] for frame in pair["frame_images"]],
                         ["first_frame","last_frame"])

    def test_reference_follows_scene(self):
        app.visual_action(self.path, self.body)
        rows = storyboard.inspect(self.path, app.load_json(self.path), app.ov.load_plan(self.plan))
        rows["scenes"].insert(0, dict(prompt="Earlier", duration=4))
        storyboard.save(self.path, rows)
        scenes = app.ov.load_plan(self.plan)["scenes"]
        self.assertNotIn("visuals", scenes[0])
        self.assertEqual(scenes[1]["visuals"], self.body["selection"])

    def test_request_and_log(self):
        app.visual_action(self.path, self.body)
        args = Namespace(plan=str(self.plan), scene="scene-01", resolution=None, aspect_ratio=None,
                         no_live_pricing=False, max_usd=0.16, confirm=True, no_wait=True)
        responses = [(200, {"data":[self.entry]}), (200, {"id":"example"})]
        with patch.dict(os.environ, OPENROUTER_API_KEY="test-value"), patch.object(
                app.ov, "http_json", side_effect=responses) as http:
            self.assertEqual(app.ov.cmd_submit(args), 0)
        frame = http.call_args.args[3]["frame_images"][0]
        self.assertEqual(frame["frame_type"], "first_frame")
        self.assertTrue(frame["image_url"]["url"].startswith("data:image/png;base64,"))
        for path in (self.plan, self.base/"generation-log/example.json"):
            self.assertNotIn("base64", path.read_text(encoding="utf-8"))

    def test_http_upload(self):
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        origin = f"http://127.0.0.1:{srv.server_port}"
        payload = dict(action="upload", name="test.png", image=base64.b64encode(self.raw.getvalue()).decode())
        req = request.Request(origin+"/api/visuals?job=project", json.dumps(payload).encode(),
                              {"Content-Type":"application/json","Origin":origin})
        with request.urlopen(req, timeout=5) as response:
            result = json.load(response)
        self.assertEqual(result["id"], self.key)
        self.assertEqual(len(result["items"]), 1)

    def test_previous_cut(self):
        storyboard.save(self.path, dict(revision=self.body["revision"], scenes=[
            dict(id="scene-01", duration=1, prompt="Red"), dict(duration=2, prompt="Next")]))
        folder = self.base / "generated"
        folder.mkdir()
        ff = visuals.build.find_ffmpeg()
        subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                        "color=red:s=720x1280:r=25:d=1[r];color=blue:s=720x1280:r=25:d=1[b];"
                        "[r][b]concat=n=2:v=1:a=0", "-preset", "ultrafast",
                        str(folder/"scene-01-720p.mp4")], check=True, timeout=30)
        job = app.load_json(self.path)
        with self.assertRaises(ValueError):
            visuals.previous_frame(self.base, job, "scene-01")
        result = app.visual_action(self.path, dict(action="previous", scene=job["timeline"][1]["id"],
                                                   revision=storyboard.revision(self.path)))
        with Image.open(visuals.asset(self.base, result["id"])) as frame:
            red, green, blue = frame.getpixel((100, 100))[:3]
            self.assertGreater(red, 220)
            self.assertLess(blue, 20)
