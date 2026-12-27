import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import media_library as lib


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.projects = {k: self.root / k / "job.json" for k in ("one", "two")}
        for path in self.projects.values():
            path.parent.mkdir()
            path.write_text("{}")
        self.target = self.projects["two"]
        self.src = self.projects["one"].parent

    def write(self, name, data):
        file = self.src / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(data)
        return file

    def index(self):
        return lib.index(self.projects, lambda p: p.name)

    def test_video_log_and_copy(self):
        src = self.write("generated/a.mp4", b"video")
        log = dict(model="example", target=str(src), request=dict(prompt="ocean", key="secret"))
        self.write("generation-log/log.json", json.dumps(log).encode())
        self.write(".env", b"secret")
        rows = self.index()
        self.assertEqual(len(rows), 2)
        self.assertNotIn("secret", json.dumps(rows))
        item = next(i for i in rows if i["kind"] == "video")
        self.assertEqual(item["prompt"], "ocean")
        history = next(i for i in rows if i["kind"] == "log")
        self.assertNotIn("url", history)
        with self.assertRaises(ValueError):
            lib.reuse(self.projects, self.target, history["id"])
        name = lib.reuse(self.projects, self.target, item["id"])
        self.assertEqual((self.target.parent / "generated" / name).read_bytes(), b"video")
        self.assertEqual(src.read_bytes(), b"video")

    def test_stale_and_traversal(self):
        path = self.write("audio/test.wav", b"before")
        key = self.index()[0]["id"]
        path.write_bytes(b"modified")
        for value in (key, "../job.json", None):
            with self.assertRaises(ValueError):
                lib.reuse(self.projects, self.target, value)

    def test_sound_and_voice(self):
        self.write("audio/layers/" + "a"*32 + ".wav", b"sound")
        self.write("audio/tts-" + "b"*32 + ".wav", b"speech").with_suffix(".json").write_text(
            json.dumps(dict(input="hello", voice="alice", model="example")))
        for item in self.index():
            lib.reuse(self.projects, self.target, item["id"])
        copies = [i for i in self.index() if i["project"] == "two"]
        self.assertEqual({i["kind"] for i in copies}, {"voice", "sound"})
        self.assertFalse(any(i["history"] for i in copies))

    def test_reference_copy(self):
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (20, 20)).save(buf, "PNG")
        key = lib.visuals.store(self.src, buf.getvalue(), "frame.png")
        item = self.index()[0]
        for _ in range(2):
            self.assertEqual(lib.reuse(self.projects, self.target, item["id"]), key)
        self.assertEqual(len(lib.visuals.library(self.target.parent)), 1)
