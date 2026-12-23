import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import app


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        for name in ("alpha", "beta"):
            brand = root / "brands" / name
            brand.mkdir(parents=True)
            (brand / "brand.json").write_text(json.dumps({
                "name": name, "assets": {"flag_3x2": "flag.png"}}))
            folder = root / "jobs" / name
            folder.mkdir(parents=True)
            (folder / "job.json").write_text(json.dumps({
                "brand": name, "output": "result.mp4",
                "timeline": [{"source": "clip.mp4"}] * 2,
                "overlays": [{"source": "card.png"}],
                "voiceover": {"file": "speech.wav"}}))
        self.job = folder / "job.json"
        self.enterContext(patch.object(app, "ROOT", root))
        self.enterContext(patch.object(app.ov, "load_local_env"))
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}/api/"

    def request(self, route, method="GET"):
        with urlopen(Request(self.base + route, method=method), timeout=5) as response:
            return json.load(response)

    def test_tab_isolation(self):
        for name in ("alpha", "beta", "alpha"):
            data = self.request("state?job=" + name)
            self.assertEqual(data["projects"], ["alpha", "beta"])
            self.assertEqual(data["brand"]["name"], name)
            self.assertEqual(data["missing"], ["clip.mp4", "card.png", "speech.wav"])

    @patch.object(app, "run_script")
    def test_invalid_or_incomplete_job(self, run):
        for name, status in (("../outside", 404), ("beta", 422)):
            with self.assertRaises(HTTPError) as error:
                self.request("rebuild?job=" + name, "POST")
            self.assertEqual(error.exception.code, status)
        run.assert_not_called()

    @patch.object(app, "run_script")
    def test_check_after_build(self, run):
        for name in ("clip.mp4", "card.png", "speech.wav"):
            (self.job.parent / name).touch()
        run.side_effect = [{"returncode": 0, "output": "built"},
                           {"returncode": 1, "output": "check failed"}]
        result = self.request("rebuild?job=beta", "POST")
        self.assertEqual(result["returncode"], 1)
        self.assertEqual([c.args for c in run.call_args_list],
                         [("build.py", str(self.job)), ("check.py", str(self.job))])
