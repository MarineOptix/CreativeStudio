import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import app
import workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.brand = dict(id="sample", name="Пример", color="#122334")
        self.job = dict(id="first", name="Demo", brand="sample", duration=10,
                        prompt="A ship", narration="Welcome")
        workspace.create(self.root, "brands", self.brand)

    def test_roundtrip(self):
        with patch.object(app, "ROOT", self.root), patch.object(app.ov, "load_local_env"):
            for duration in (5, 10, 15):
                code = f"clip-{duration}"
                workspace.create(self.root, "jobs", dict(self.job, id=code, duration=duration))
                path = app.catalog()[code]
                data = app.state_payload(path)
                plan = data["plan"]
                self.assertEqual(data["brand"]["name"], "Пример")
                self.assertEqual(data["voiceover"]["text"], "Welcome")
                self.assertEqual(data["job"]["format"]["duration"], duration)
                self.assertEqual(data["missing"], ["generated/scene-01-720p.mp4"])
                output = app.ov.target_for(plan, path.with_name("generation.json"),
                                           plan["scenes"][0], "720p")
                self.assertEqual(output.resolve(), (path.parent / data["missing"][0]).resolve())

    def test_invalid_inputs(self):
        for changes in (dict(id="../test"), dict(id="con"), dict(id=".."),
                        dict(brand="unknown"), dict(duration=7), dict(prompt=" ")):
            with self.assertRaises(ValueError):
                workspace.create(self.root, "jobs", dict(self.job, **changes))
        self.assertFalse((self.root / "jobs").exists())

    def test_existing_job_and_brand_are_preserved(self):
        workspace.create(self.root, "jobs", self.job)
        for kind, body, file in [("jobs", self.job, "job.json"), ("brands", self.brand, "brand.json")]:
            with self.assertRaises(ValueError):
                workspace.create(self.root, kind, dict(body, name="changed"))
            saved = json.loads((self.root / kind / body["id"] / file).read_text(encoding="utf-8"))
            self.assertEqual(saved.get("title", saved.get("name")), body["name"])

    def test_existing_export(self):
        (self.root / "output").mkdir()
        (self.root / "output/first.mp4").touch()
        with self.assertRaises(ValueError):
            workspace.create(self.root, "jobs", self.job)
