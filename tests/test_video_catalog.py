import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib import request, error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import app
import storyboard
import video_catalog as vc
import workspace


def model(name, prices, durations=(4, 6, 8)):
    return dict(id=name, supported_resolutions=["720p", "1080p"],
                supported_aspect_ratios=["9:16", "16:9"], generate_audio=True,
                supported_durations=list(durations), pricing_skus=prices)


class VideoModels(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(vc, "_cache", None))
        self.veo = model("google/veo-3.1", dict(duration_seconds_without_audio="0.20",
                                               duration_seconds_with_audio="0.40"))
        self.grok = model(app.ov.MODEL_ID, app.ov.DEFAULT_PRICING, range(1, 16))
        self.http = self.enterContext(patch.object(app.ov, "http_json",
                                     return_value=(200, {"data": [self.grok, self.veo]})))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enterContext(patch.object(app, "ROOT", root))
        workspace.create(root, "brands", dict(id="demo", name="Test", color="#4477aa"))
        workspace.create(root, "jobs", dict(id="sample", brand="demo", name="Test",
                                            duration=5, prompt="A ship"))
        self.job = root / "jobs/sample/job.json"
        storyboard.save(self.job, dict(revision=storyboard.revision(self.job), scenes=[
            dict(duration=6, prompt="A"), dict(duration=5, prompt="B")]))
        self.plan = app.providers.video_plan(self.job)
        self.scene = self.plan["scenes"][0]["id"]
        self.body = dict(scene=self.scene, model=self.veo["id"], resolution="720p",
                         revision=storyboard.revision(self.job))

    def test_sku_units(self):
        self.assertEqual(vc.rate(self.grok["pricing_skus"], "720p", False), 0.03)
        self.assertEqual(vc.rate(self.veo["pricing_skus"], "720p", True), 0.4)
        self.assertEqual(vc.rate({"per-video-second":"0.5","per-video-second-1080p":"0.75"},
                                 "1080p", False), 0.75)
        for sku in ({"tokens":"10"}, {"duration_seconds":"NaN"}, {"duration_seconds":"-1"}):
            self.assertIsNone(vc.rate(sku, "720p", False))

    def test_incompatible(self):
        quote = app.quote_payload(True, self.job)
        second = self.plan["scenes"][1]["id"]
        self.assertIn("error", quote["comparisons"]["720p"][second][self.veo["id"]])
        with self.assertRaises(ValueError):
            app.select_video_model(self.job, dict(self.body, scene=second))

    def test_no_live_data(self):
        self.http.side_effect = RuntimeError("offline")
        self.assertFalse(app.quote_payload(True, self.job)["online"])
        with self.assertRaises(ValueError):
            vc.catalog(app.ov, True, strict=True)

    def test_mixed_models(self):
        app.quote_payload(True, self.job)
        app.select_video_model(self.job, self.body)
        prices = app.quote_payload(False, self.job)["resolutions"]["720p"]
        self.assertEqual(prices["total"], 1.35)
        self.assertEqual(prices[self.scene], 1.2)
        plan = app.providers.video_plan(self.job)
        for scene, expected in zip(plan["scenes"], (self.veo["id"], self.grok["id"])):
            self.assertEqual(app.ov.build_request(plan, scene, "720p", "9:16", False)["model"], expected)
        with self.assertRaises(ValueError):
            app.select_video_model(self.job, self.body)

    @patch.dict(os.environ, OPENROUTER_API_KEY="test-value")
    @patch.object(app, "run_script")
    def test_http_reprice(self, run):
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        origin = f"http://127.0.0.1:{srv.server_port}"
        def send(route, data=None):
            raw = json.dumps(data).encode() if data else None
            url = origin + "/api/" + route + "?job=sample&live=1"
            req = request.Request(url, raw, {"Origin": origin, "Content-Type":"application/json"})
            with request.urlopen(req, timeout=5) as response:
                return json.load(response)
        send("quote")
        saved = send("video-model", self.body)
        self.assertEqual(send("quote")["resolutions"]["720p"]["total"], 1.35)
        self.veo["pricing_skus"]["duration_seconds_without_audio"] = "0.30"
        with self.assertRaises(error.HTTPError) as err:
            send("generate", dict(self.body, revision=saved["revision"], prompt="A", max_usd=2,
                                  estimate=1.2, confirm=True))
        self.assertEqual(err.exception.code, 400)
        run.assert_not_called()
        run.return_value = {"returncode":0, "output":"mock"}
        send("generate", dict(self.body, revision=saved["revision"], prompt="A", max_usd=2,
                              estimate=1.8, confirm=True))
        run.assert_called_once()
