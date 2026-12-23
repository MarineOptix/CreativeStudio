#!/usr/bin/env python3
"""Gemini TTS for PassMuster voiceovers.

Uses the same Interactions API request shape as the production
interview-prep adapter: model gemini-3.8-flash-lite-tts, voice Kore.

Safety:
- the key is read only from GEMINI_API_KEY (environment or creative-studio/.env);
- the key is never printed;
- a missing key or an API error is reported, never replaced by another voice;
- the cache key includes model, voice, instruction and text;
- the result is saved as 48 kHz stereo PCM WAV.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))
sys.path.insert(0, str(ROOT / ".deps"))

from openrouter_video import load_local_env  # noqa: E402

load_local_env()

DEFAULT_MODEL = "gemini-3.8-flash-lite-tts"
DEFAULT_VOICE = "Kore"
DEFAULT_BASE = "https://generativelanguage.googleapis.com"
CACHE_DIR = ROOT / "cache" / "tts"


class GeminiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def find_ffmpeg() -> str:
    for name in ("FFMPEG_BINARY", "FFMPEG"):
        value = os.environ.get(name)
        if value and Path(value).exists():
            return value
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise GeminiError("ffmpeg not found; run .\\setup.ps1 or set FFMPEG_BINARY")


def find_audio(node, depth: int = 0):
    if node is None or depth > 6:
        return None
    if isinstance(node, dict):
        if (node.get("type") == "audio"
                and isinstance(node.get("data"), str) and node["data"]):
            return {
                "data": node["data"],
                "mime_type": node.get("mime_type") or "audio/wav",
            }
        for value in node.values():
            found = find_audio(value, depth + 1)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = find_audio(value, depth + 1)
            if found:
                return found
    return None


def post_json(url: str, key: str, body: dict, timeout: int = 180) -> dict:
    payload = json.dumps(body).encode("utf-8")
    req = request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise GeminiError(f"Gemini HTTP {exc.code}: {detail[:500]}", exc.code) from exc
    except error.URLError as exc:
        raise GeminiError(f"Gemini network error: {exc.reason}") from exc


def _mime_extension(mime_type: str, raw: bytes) -> tuple[str, list[str]]:
    """Return extension and extra ffmpeg input flags for raw audio bytes."""
    mime = (mime_type or "").lower()
    if raw[:4] == b"RIFF" or "wav" in mime:
        return ".wav", []
    if raw[:3] == b"ID3" or "mpeg" in mime or "mp3" in mime:
        return ".mp3", []
    if raw[:4] == b"OggS" or "ogg" in mime:
        return ".ogg", []
    if "l16" in mime or "pcm" in mime or "raw" in mime:
        rate = 24000
        for part in mime.split(";"):
            if part.strip().startswith("rate="):
                try:
                    rate = int(part.strip().split("=", 1)[1])
                except ValueError:
                    pass
        return ".pcm", ["-f", "s16le", "-ar", str(rate), "-ac", "1"]
    if raw[:4] == b"\x1a\x45\xdf\xa3" or "webm" in mime:
        return ".webm", []
    if "mp4" in mime or "m4a" in mime:
        return ".m4a", []
    return ".bin", []


def convert_to_wav(raw: bytes, mime_type: str, destination: Path) -> None:
    ffmpeg = find_ffmpeg()
    extension, input_flags = _mime_extension(mime_type, raw)
    temporary_dir = CACHE_DIR
    temporary_dir.mkdir(parents=True, exist_ok=True)
    source = temporary_dir / f".{uuid.uuid4().hex}{extension}"
    try:
        source.write_bytes(raw)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".tmp.wav")
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            *input_flags, "-i", str(source),
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(temporary),
        ]
        process = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        if process.returncode != 0:
            raise GeminiError(f"audio conversion failed: {process.stderr[-500:]}")
        temporary.replace(destination)
    finally:
        source.unlink(missing_ok=True)


def wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate())
    except Exception:
        return 0.0


def cache_paths(model: str, voice: str, instruction: str, text: str) -> tuple[Path, Path]:
    key = hashlib.sha256(json.dumps({
        "provider": "gemini",
        "model": model,
        "voice": voice,
        "instruction": instruction,
        "text": text,
    }, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{key}.wav", CACHE_DIR / f"{key}.json"


def synthesize(text: str, out_path: Path, *, model: str, voice: str,
               instruction: str, key: str, base_url: str) -> dict:
    cached_wav, metadata_path = cache_paths(model, voice, instruction, text)
    if cached_wav.exists():
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached_wav, out_path)
        return {
            "path": str(out_path), "cached": True,
            "duration": wav_duration(out_path),
            "model": model, "voice": voice,
        }

    url = f"{base_url.rstrip('/')}/v1beta/interactions"
    body = {
        "model": model,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": text}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
        "store": False,
    }

    last_error: Exception | None = None
    for attempt in (1, 2):
        try:
            response = post_json(url, key, body)
            found = find_audio(response)
            if not found:
                raise GeminiError("Gemini answered without audio")
            raw = base64.b64decode(found["data"])
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            convert_to_wav(raw, found["mime_type"], cached_wav)
            metadata_path.write_text(json.dumps({
                "provider": "gemini",
                "model": model,
                "voice": voice,
                "instruction": instruction,
                "text": text,
                "mime_type": found["mime_type"],
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached_wav, out_path)
            return {
                "path": str(out_path), "cached": False,
                "duration": wav_duration(out_path),
                "model": model, "voice": voice,
            }
        except GeminiError as exc:
            last_error = exc
            if exc.status is not None and exc.status < 500:
                raise
            if attempt == 1:
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt == 1:
                continue
            raise
    raise last_error or GeminiError("speech synthesis failed")


def load_brand(brand_id: str) -> dict:
    path = ROOT / "brands" / brand_id / "brand.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brand", default="passmuster")
    parser.add_argument("--text", help="text to synthesize")
    parser.add_argument("--text-file", help="UTF-8 file with the text")
    parser.add_argument("--out", required=True, help="output WAV path")
    parser.add_argument("--model")
    parser.add_argument("--voice")
    parser.add_argument("--instruction")
    parser.add_argument("--max-duration", type=float, default=10.0)
    args = parser.parse_args()

    brand = load_brand(args.brand)
    voice_config = brand.get("voice", {})
    model = args.model or os.environ.get("GEMINI_TTS_MODEL") or voice_config.get("model") or DEFAULT_MODEL
    voice = args.voice or os.environ.get("GEMINI_VOICE") or voice_config.get("voice") or DEFAULT_VOICE
    instruction = args.instruction or voice_config.get("instruction") or ""

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8").strip()
    elif args.text:
        text = args.text.strip()
    else:
        print("error: pass --text or --text-file", file=sys.stderr)
        return 2
    if not text:
        print("error: text is empty", file=sys.stderr)
        return 2

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        print("error: GEMINI_API_KEY is not set in the environment or .env", file=sys.stderr)
        return 2

    base_url = os.environ.get("GEMINI_BASE_URL") or DEFAULT_BASE
    out = Path(args.out).resolve()
    try:
        result = synthesize(text, out, model=model, voice=voice,
                            instruction=instruction, key=key, base_url=base_url)
    except GeminiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    duration = result["duration"]
    print(f"audio -> {out}")
    print(f"model: {model}  voice: {voice}  cached: {result['cached']}")
    print(f"duration: {duration:.2f}s")
    if duration > args.max_duration:
        print(f"WARNING: duration exceeds {args.max_duration:.2f}s; shorten the text", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
