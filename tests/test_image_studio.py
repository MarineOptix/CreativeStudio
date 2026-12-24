import base64
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import image_studio as studio
from PIL import Image


class ImageStudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "job.json"
        buf = io.BytesIO()
        Image.new("RGB", (36, 24), "red").save(buf, "PNG")
        self.raw = buf.getvalue()
        self.posts = []
        self.price = dict(billable="output_image", unit="megapixel", cost_usd="0.03", variant="2k")
        self.params = dict(resolution=dict(values=["2K"]), input_references=dict(max=1))
        self.output = dict(data=[dict(b64_json=base64.b64encode(self.raw).decode())], usage=dict(cost=0.02))
        for ctx in (patch.dict(os.environ, OPENROUTER_API_KEY="fixture"),
                    patch.object(studio.ov, "http_json", side_effect=self.request)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.quote = studio.quote("test/model")
        self.body = dict(model="test/model", prompt="mountains", resolution="2K",
                         confirm=True, revision=self.quote["revision"])

    def request(self, method, url, **kwargs):
        if method == "POST":
            self.assertEqual(url, studio.API)
            self.posts.append(kwargs["payload"])
            return 200, self.output
        if url == studio.API + "/models":
            return 200, dict(data=[dict(id="test/model", supported_parameters=self.params)])
        self.assertEqual(url, studio.API + "/models/test/model/endpoints")
        return 200, dict(endpoints=[dict(provider_name="Example", pricing=[self.price])])

    def test_roundtrip(self):
        self.assertEqual(self.quote["prices"][0]["variant"], "2k")
        result = studio.generate(self.job, self.body)
        self.assertEqual(result["original"].read_bytes(), self.raw)
        self.assertEqual(result["cost"], 0.02)
        self.assertEqual(studio.visuals.library(self.job.parent)[0]["id"], result["id"])
        self.assertNotIn("input_references", self.posts[0])
        studio.generate(self.job, dict(self.body, reference=result["id"]))
        ref = self.posts[1]["input_references"][0]
        self.assertTrue(ref["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(self.posts[1]["resolution"], "2K")

    def test_validation(self):
        for change in (dict(confirm=False), dict(resolution="8K"), dict(prompt=" "), dict(reference="../a")):
            with self.assertRaises(ValueError):
                studio.generate(self.job, dict(self.body, **change))
        self.assertFalse(self.posts)

    def test_requote(self):
        for price in ("0.10", "nan", -1, None):
            self.price["cost_usd"] = price
            with self.assertRaises(ValueError):
                studio.generate(self.job, self.body)
        self.assertFalse(self.posts)

    def test_bad_response_no_retry(self):
        self.output = {"data": [{"b64_json": "broken"}]}
        with self.assertRaises(RuntimeError):
            studio.generate(self.job, self.body)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(studio.visuals.library(self.job.parent), [])

    def test_provider_error_redacted(self):
        with patch.object(studio.ov, "http_json", side_effect=studio.ov.ApiError(403, b"private")):
            with self.assertRaisesRegex(RuntimeError, "^OpenRouter HTTP 403") as error:
                studio.catalog()
            self.assertNotIn("private", str(error.exception))
