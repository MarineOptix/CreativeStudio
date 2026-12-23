"""Per-user credentials for the Windows panel, outside the project tree."""
import ctypes as ct
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

NAMES = {"openrouter": "OPENROUTER_API_KEY", "gemini": "GEMINI_API_KEY",
         "openai": "OPENAI_API_KEY"}


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def dpapi(raw, decrypt=False):
    buffer = ct.create_string_buffer(raw)
    source = Blob(len(raw), ct.addressof(buffer))
    output = Blob()
    api = ct.WinDLL("crypt32", use_last_error=True)
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    # Current user scope, CRYPTPROTECT_UI_FORBIDDEN.
    if not fn(ct.byref(source), None, None, None, None, 1, ct.byref(output)):
        raise OSError("Windows credential operation failed")
    try:
        return ct.string_at(output.data, output.size)
    finally:
        ct.memset(output.data, 0, output.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(output.data))


class KeyStore:
    def __init__(self, folder=None):
        self.base = {p: os.getenv(name) for p, name in NAMES.items()}
        local = os.environ.get("LOCALAPPDATA")
        self.folder = folder or (Path(local) / "CreativeStudio" / "keys"
                                 if local and os.name == "nt" else None)
        self.sources = {}
        for provider, name in NAMES.items():
            self.sources[provider] = "external" if self.base[provider] else "unset"
            if self.folder:
                try:
                    raw = self.path(provider).read_bytes()
                    os.environ[name] = dpapi(raw, decrypt=True).decode("ascii")
                    self.sources[provider] = "windows"
                except FileNotFoundError:
                    pass
                except (OSError, ValueError):
                    self.sources[provider] = "error"

    def path(self, provider):
        return self.folder / (provider + ".dpapi")

    def status(self):
        return {"available": bool(self.folder), "sources": self.sources.copy(),
                "configured": {p: bool(os.getenv(n)) for p, n in NAMES.items()}}

    def change(self, body):
        provider = body.get("provider")
        if not self.folder or not isinstance(provider, str) or provider not in NAMES:
            raise ValueError("Invalid provider or storage unavailable")
        path, name = self.path(provider), NAMES[provider]
        if body.get("action") == "delete":
            path.unlink(missing_ok=True)
            if self.base[provider]:
                os.environ[name] = self.base[provider]
                self.sources[provider] = "external"
            else:
                os.environ.pop(name, None)
                self.sources[provider] = "unset"
            return
        value = body.get("key")
        if (body.get("action") != "save" or not isinstance(value, str)
                or not 8 <= len(value) <= 2048 or not value.isascii()
                or not value.isprintable() or " " in value):
            raise ValueError("Invalid credential")
        encrypted = dpapi(value.encode("ascii"))
        self.folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.folder, delete=False) as tmp:
            tmp.write(encrypted)
        try:
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        os.environ[name] = value
        self.sources[provider] = "windows"
