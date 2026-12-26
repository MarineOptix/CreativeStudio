import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import storyboard as board
import workspace


class BoardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        workspace.create(root, "brands", dict(id="demo", name="Test", color="#4477aa"))
        workspace.create(root, "jobs", dict(id="sample", brand="demo", name="Test",
                                            duration=5, prompt="A ship"))
        self.job = root / "jobs/sample/job.json"
        self.plan = self.job.with_name("generation.json")
        self.body = board.inspect(self.job, self.read(), board.video.load_plan(self.plan))

    def read(self):
        return json.loads(self.job.read_text(encoding="utf-8"))

    def test_move_delete_and_takes(self):
        for file in ("audio/voice.wav", "generated/take.mp4"):
            path = self.job.parent / file
            path.parent.mkdir()
            path.touch()
        self.body.update(audio="voice.wav")
        self.body["scenes"].insert(0, dict(duration=3, prompt="Harbour", take="take.mp4"))
        board.save(self.job, self.body)
        data = self.read()
        self.assertEqual(data["format"]["duration"], 8)
        self.assertEqual(data["timeline"][1]["start"], 3)
        self.assertEqual(data["voiceover"]["file"], "audio/voice.wav")
        plan = board.video.load_plan(self.plan)
        updated = board.inspect(self.job, data, plan)
        updated["scenes"].pop(0)
        board.save(self.job, updated)
        self.assertTrue(path.exists())
        self.assertEqual(self.read()["format"]["duration"], 5)

    def test_revision(self):
        board.video.save_scene_prompt(self.plan, "scene-01", "New prompt")
        with self.assertRaises(ValueError):
            board.save(self.job, self.body)

    def test_bad_rows_do_not_modify_manifests(self):
        original = board.revision(self.job)
        row = self.body["scenes"][0]
        for rows in ([], [row, row], [dict(row, duration=16)], [dict(row, prompt="")],
                     [dict(row, take="../other.mp4")], [dict(row, id="../test")]):
            with self.assertRaises(ValueError):
                board.save(self.job, dict(self.body, scenes=rows))
            self.assertEqual(original, board.revision(self.job))

    def test_take_collision(self):
        plan = board.video.load_plan(self.plan)
        args = plan, self.plan, plan["scenes"][0], "720p"
        first = board.video.target_for(*args)
        first.parent.mkdir()
        first.write_bytes(b"original")
        self.assertNotEqual(first, board.video.target_for(*args))
        self.assertEqual(first.read_bytes(), b"original")

    def test_rollback(self):
        original = board.revision(self.job)
        replace = Path.replace
        def fail_second(path, dest):
            if dest == self.job:
                raise OSError("test")
            return replace(path, dest)
        with patch.object(Path, "replace", fail_second), self.assertRaises(OSError):
            board.save(self.job, self.body)
        self.assertEqual(original, board.revision(self.job))

    def test_timeline(self):
        row = self.body["scenes"][0]
        for offset in (-1, 0.01, float("nan")):
            row.update(offset=offset)
            with self.assertRaises(ValueError):
                board.save(self.job, self.body)
        row.update(offset=0.5, transition="black", duration=3)
        self.body["scenes"].insert(0, dict(duration=2, prompt="Sea"))
        board.save(self.job, self.body)
        clip = self.read()["timeline"][1]
        self.assertEqual((clip["start"], clip["end"], clip["source_in"], clip["source_out"]), (2, 5, .5, 3.5))
        saved = board.inspect(self.job, self.read(), board.video.load_plan(self.plan))
        self.assertEqual(saved["scenes"][1]["transition"], "black")
        self.assertEqual(saved["scenes"][1]["offset"], .5)

    def test_legacy_protected(self):
        job = self.read()
        job["overlays"] = [{"source": "title.png"}]
        self.assertFalse(board.editable(job, board.video.load_plan(self.plan)))
