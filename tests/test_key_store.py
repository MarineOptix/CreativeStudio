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
from key_store import KeyStore, NAMES


class KeyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(patch.dict(os.environ))
        for name in NAMES.values():
            os.environ.pop(name, None)
        os.environ["OPENAI_API_KEY"] = "external-test-value"
        self.store = KeyStore(self.folder)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_roundtrip(self):
        for provider, name in NAMES.items():
            for value in ("first-test-value", "second-test-value"):
                self.store.change(dict(provider=provider, action="save", key=value))
                self.assertNotIn(value.encode(), self.store.path(provider).read_bytes())
                os.environ.pop(name)
                reopened = KeyStore(self.folder)
                self.assertEqual(os.environ[name], value)
                self.assertNotIn(value, json.dumps(reopened.status()))
            self.store.change(dict(provider=provider, action="delete"))
            self.assertFalse(self.store.path(provider).exists())
        self.assertEqual(os.environ["OPENAI_API_KEY"], "external-test-value")
        self.assertNotIn("GEMINI_API_KEY", os.environ)

    def test_reject_bad_inputs(self):
        for provider, value in (("../invalid", "test-value"), ("openai", "bad\nvalue"),
                                ("gemini", ""), ("openrouter", "a"*2049)):
            with self.assertRaises(ValueError):
                self.store.change(dict(action="save", provider=provider, key=value))
        self.assertEqual(list(self.folder.iterdir()), [])

    @patch("key_store.dpapi", side_effect=OSError("test failure"))
    def test_error_preserves_external(self, _):
        with self.assertRaises(OSError):
            self.store.change(dict(provider="openai", action="save", key="replacement"))
        self.assertEqual(os.environ["OPENAI_API_KEY"], "external-test-value")

    @patch("key_store.dpapi", return_value=b"encrypted-test-data")
    def test_http(self, _):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.keys = self.store
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        url = origin + "/api/keys"
        payload = json.dumps(dict(provider="gemini", action="save", key="fake-test-value")).encode()
        with request.urlopen(url, timeout=5) as response:
            self.assertNotIn(b"external-test-value", response.read())
        for source in ("https://example.org", "", origin):
            req = request.Request(url, payload, {"Origin": source, "Content-Type": "application/json"})
            if source != origin:
                with self.assertRaises(error.HTTPError) as err:
                    request.urlopen(req, timeout=5)
                self.assertEqual(err.exception.code, 403)
                self.assertNotIn("GEMINI_API_KEY", os.environ)
            else:
                with request.urlopen(req, timeout=5) as response:
                    raw = response.read()
                    self.assertNotIn(b"fake-test-value", raw)
                    self.assertEqual(json.loads(raw)["sources"]["gemini"], "windows")
