#!/usr/bin/env python3
"""Local browser panel for MarineOptix Creative Studio.

Loopback only. It shows the job, plays the built MP4, runs the local
build/check/endcard scripts, and quotes OpenRouter prices. It never submits a
paid generation and never reads the API key value.

Usage:
    python studio/app.py --port 8765
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import sys
import threading
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))

import openrouter_video as ov  # noqa: E402

DEFAULT_JOB = ROOT / "jobs" / "pilot-c-15s" / "job.json"
G4_JOB = ROOT / "jobs" / "g4-promotion" / "job.json"
G5_JOB = ROOT / "jobs" / "g5-promo" / "job.json"
G6_JOB = ROOT / "jobs" / "g6-viral" / "job.json"
G7_JOB = ROOT / "jobs" / "g7-company-fleet" / "job.json"
G8_JOB = ROOT / "jobs" / "g8-company-check" / "job.json"
G9_JOB = ROOT / "jobs" / "g9-company-office" / "job.json"
G10_JOB = ROOT / "jobs" / "g10-company-viral" / "job.json"
JOB_PATH = DEFAULT_JOB
OPERATION_LOCK = threading.Lock()
PROMPT_LOCK = threading.Lock()
ALLOWED_MEDIA_ROOTS = (
    (ROOT / "output").resolve(),
    (ROOT / "jobs").resolve(),
    (ROOT / "brands").resolve(),
    (ROOT / "library").resolve(),
)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def media_url(path: Path) -> str:
    relative = path.resolve().relative_to(ROOT).as_posix()
    return "/media/" + urllib.parse.quote(relative)


def plan_path() -> Path:
    return JOB_PATH.parent / "generation.json"


def quote_payload(live: bool) -> dict:
    path = plan_path()
    plan = ov.load_plan(path)
    pricing, source = ov.pricing_for(live)
    defaults = plan.get("defaults", {})
    resolutions: dict[str, dict] = {}
    for resolution in ov.RESOLUTIONS:
        costs: dict[str, float] = {}
        total = 0.0
        for scene in plan["scenes"]:
            request = ov.build_request(
                plan, scene, resolution,
                defaults.get("aspect_ratio", "9:16"),
                defaults.get("generate_audio", False),
            )
            cost, _, _ = ov.estimate(request, pricing)
            costs[scene["id"]] = round(cost, 4)
            total += cost
        costs["total"] = round(total, 4)
        resolutions[resolution] = costs
    return {
        "source": source,
        "default": defaults.get("resolution", "720p"),
        "scenes": [{"id": s["id"], "duration": s["duration"]} for s in plan["scenes"]],
        "resolutions": resolutions,
    }


def state_payload() -> dict:
    ov.load_local_env()
    job = load_json(JOB_PATH)
    brand_dir = ROOT / "brands" / job["brand"]
    brand = load_json(brand_dir / "brand.json")
    output = (JOB_PATH.parent / job["output"]).resolve()
    sheet = output.with_name(output.stem + "-sheet.jpg")
    flag = (brand_dir / brand["assets"]["flag_3x2"]).resolve()
    plan_file = plan_path()
    plan = ov.load_plan(plan_file) if plan_file.exists() else None
    if plan:
        for scene in plan["scenes"]:
            scene["display_prompt"] = ov.full_prompt(plan, scene)
            scene["has_override"] = bool((scene.get("prompt_override") or "").strip())
    ledger: list[dict] = []
    ledger_file = JOB_PATH.parent / "generation-log" / "ledger.jsonl"
    if ledger_file.exists():
        for line in ledger_file.read_text(encoding="utf-8").splitlines():
            try:
                ledger.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    output_exists = output.exists()
    g4_final = (ROOT / "output" / "g4-promotion-10s.mp4").resolve()
    g4_final_exists = g4_final.exists()
    g5_final = (ROOT / "output" / "g5-company-promo-10s.mp4").resolve()
    g5_final_exists = g5_final.exists()
    g6_final = (ROOT / "output" / "g6-viral-promotion-10s.mp4").resolve()
    g6_final_exists = g6_final.exists()
    g7_final = (ROOT / "output" / "g7-company-fleet-15s.mp4").resolve()
    g7_final_exists = g7_final.exists()
    g8_final = (ROOT / "output" / "g8-company-check-10s.mp4").resolve()
    g8_final_exists = g8_final.exists()
    g9_final = (ROOT / "output" / "g9-company-office-10s.mp4").resolve()
    g9_final_exists = g9_final.exists()
    g10_final = (ROOT / "output" / "g10-company-viral-10s.mp4").resolve()
    g10_final_exists = g10_final.exists()
    generated = []
    generated_dir = JOB_PATH.parent / "generated"
    if generated_dir.exists():
        for item in sorted(generated_dir.glob("*.mp4"),
                           key=lambda p: p.stat().st_mtime_ns, reverse=True):
            generated.append({
                "name": item.name,
                "url": media_url(item),
                "size_bytes": item.stat().st_size,
                "mtime": datetime.fromtimestamp(item.stat().st_mtime)
                .isoformat(timespec="seconds"),
                "mtime_ns": item.stat().st_mtime_ns,
            })
    return {
        "job": job,
        "brand": brand,
        "flag_url": media_url(flag) if flag.exists() else "",
        "output": {
            "exists": output_exists,
            "url": media_url(output) if output_exists else "",
            "size_bytes": output.stat().st_size if output_exists else 0,
            "mtime": (datetime.fromtimestamp(output.stat().st_mtime)
                      .isoformat(timespec="seconds") if output_exists else None),
            "mtime_ns": output.stat().st_mtime_ns if output_exists else 0,
        },
        "generated": generated,
        "g4_final": {
            "exists": g4_final_exists,
            "url": media_url(g4_final) if g4_final_exists else "",
            "size_bytes": g4_final.stat().st_size if g4_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g4_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g4_final_exists else None),
            "mtime_ns": g4_final.stat().st_mtime_ns if g4_final_exists else 0,
        },
        "g5_final": {
            "exists": g5_final_exists,
            "url": media_url(g5_final) if g5_final_exists else "",
            "size_bytes": g5_final.stat().st_size if g5_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g5_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g5_final_exists else None),
            "mtime_ns": g5_final.stat().st_mtime_ns if g5_final_exists else 0,
        },
        "g6_final": {
            "exists": g6_final_exists,
            "url": media_url(g6_final) if g6_final_exists else "",
            "size_bytes": g6_final.stat().st_size if g6_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g6_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g6_final_exists else None),
            "mtime_ns": g6_final.stat().st_mtime_ns if g6_final_exists else 0,
        },
        "g7_final": {
            "exists": g7_final_exists,
            "url": media_url(g7_final) if g7_final_exists else "",
            "size_bytes": g7_final.stat().st_size if g7_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g7_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g7_final_exists else None),
            "mtime_ns": g7_final.stat().st_mtime_ns if g7_final_exists else 0,
        },
        "g8_final": {
            "exists": g8_final_exists,
            "url": media_url(g8_final) if g8_final_exists else "",
            "size_bytes": g8_final.stat().st_size if g8_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g8_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g8_final_exists else None),
            "mtime_ns": g8_final.stat().st_mtime_ns if g8_final_exists else 0,
        },
        "g9_final": {
            "exists": g9_final_exists,
            "url": media_url(g9_final) if g9_final_exists else "",
            "size_bytes": g9_final.stat().st_size if g9_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g9_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g9_final_exists else None),
            "mtime_ns": g9_final.stat().st_mtime_ns if g9_final_exists else 0,
        },
        "g10_final": {
            "exists": g10_final_exists,
            "url": media_url(g10_final) if g10_final_exists else "",
            "size_bytes": g10_final.stat().st_size if g10_final_exists else 0,
            "mtime": (datetime.fromtimestamp(g10_final.stat().st_mtime)
                      .isoformat(timespec="seconds") if g10_final_exists else None),
            "mtime_ns": g10_final.stat().st_mtime_ns if g10_final_exists else 0,
        },
        "sheet_url": media_url(sheet) if sheet.exists() else "",
        "timeline": job.get("timeline", []),
        "captions": job.get("captions", []),
        "voiceover": job.get("voiceover"),
        "plan": plan,
        "openrouter_configured": bool(os.environ.get("OPENROUTER_API_KEY")),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        "ledger": ledger,
        "ledger_file": str(ledger_file),
    }


def run_script(script: str, *args: str, timeout: int = 300) -> dict:
    command = [sys.executable, str(ROOT / "studio" / script), *args]
    process = subprocess.run(
        command,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return {"returncode": process.returncode, "output": process.stdout}


class Handler(BaseHTTPRequestHandler):
    server_version = "CreativeStudio/0.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: bytes, content_type: str,
              extra: list[tuple[str, str]] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in extra or []:
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html = (ROOT / "studio" / "panel.html").read_text(encoding="utf-8")
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/state":
            try:
                self._json(200, state_payload())
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"error": str(exc)})
            return
        if parsed.path == "/api/quote":
            query = urllib.parse.parse_qs(parsed.query)
            live = query.get("live", ["0"])[0] in ("1", "true", "yes")
            try:
                self._json(200, quote_payload(live))
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"error": str(exc)})
            return
        if parsed.path.startswith("/media/"):
            self._serve_media(urllib.parse.unquote(parsed.path[len("/media/"):]))
            return
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        self._json(404, {"error": "not found"})

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/prompt":
            if not PROMPT_LOCK.acquire(blocking=False):
                self._json(409, {"error": "another prompt save is already running"})
                return
            try:
                payload = self._read_json()
                scene_id = str(payload.get("scene") or "")
                prompt = payload.get("prompt")
                if not scene_id or not isinstance(prompt, str):
                    self._json(400, {"error": "scene and prompt are required"})
                    return
                if len(prompt) > 20000:
                    self._json(400, {"error": "prompt is too long (max 20000 characters)"})
                    return
                plan = ov.save_scene_prompt(plan_path(), scene_id, prompt)
                selected = ov.find_scene(plan, scene_id)
                self._json(200, {
                    "ok": True,
                    "scene": scene_id,
                    "has_override": bool((selected.get("prompt_override") or "").strip()),
                })
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except SystemExit as exc:
                self._json(404, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"error": str(exc)})
            finally:
                PROMPT_LOCK.release()
            return
        if parsed.path == "/api/generate":
            if not OPERATION_LOCK.acquire(blocking=False):
                self._json(409, {"error": "another local operation is already running"})
                return
            try:
                payload = self._read_json()
                ov.load_local_env()
                if not os.environ.get("OPENROUTER_API_KEY"):
                    self._json(400, {"error": "OPENROUTER_API_KEY не задан локально"})
                    return
                if payload.get("confirm") is not True:
                    self._json(400, {"error": "нужно подтвердить платный вызов"})
                    return
                scene_id = str(payload.get("scene") or "")
                prompt = payload.get("prompt")
                resolution = str(payload.get("resolution") or "")
                if not scene_id or not isinstance(prompt, str) or not prompt.strip():
                    self._json(400, {"error": "scene и непустой prompt обязательны"})
                    return
                if resolution not in ov.RESOLUTIONS:
                    self._json(400, {"error": f"недопустимое разрешение: {resolution}"})
                    return
                try:
                    max_usd = float(payload.get("max_usd"))
                except (TypeError, ValueError):
                    self._json(400, {"error": "max_usd должен быть числом"})
                    return
                if max_usd <= 0:
                    self._json(400, {"error": "max_usd должен быть больше нуля"})
                    return
                path = plan_path()
                plan = ov.load_plan(path)
                scene = ov.find_scene(plan, scene_id)
                defaults = plan.get("defaults", {})
                request = ov.build_request(
                    plan, scene, resolution,
                    defaults.get("aspect_ratio", "9:16"),
                    bool(defaults.get("generate_audio", False)),
                )
                pricing, _ = ov.pricing_for(True)
                estimate_usd, _, _ = ov.estimate(request, pricing)
                if max_usd + 1e-9 < estimate_usd:
                    self._json(400, {
                        "error": f"лимит ${max_usd:.2f} меньше оценки ${estimate_usd:.2f}"
                    })
                    return
                ov.save_scene_prompt(path, scene_id, prompt)
                result = run_script(
                    "openrouter_video.py", "submit", str(path),
                    "--scene", scene_id, "--resolution", resolution,
                    "--max-usd", f"{max_usd:.2f}", "--confirm",
                    timeout=1200,
                )
                self._json(200, result)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except SystemExit as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"error": str(exc)})
            finally:
                OPERATION_LOCK.release()
            return
        if parsed.path not in ("/api/rebuild", "/api/check", "/api/endcard", "/api/build-g4", "/api/build-g5", "/api/build-g6", "/api/build-g7", "/api/build-g8", "/api/build-g9", "/api/build-g10"):
            self._json(404, {"error": "not found"})
            return
        if not OPERATION_LOCK.acquire(blocking=False):
            self._json(409, {"error": "another local operation is already running"})
            return
        try:
            if parsed.path == "/api/rebuild":
                result = run_script("build.py", str(JOB_PATH))
            elif parsed.path == "/api/check":
                result = run_script("check.py", str(JOB_PATH))
            elif parsed.path == "/api/build-g4":
                build = run_script("build.py", str(G4_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G4_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g5":
                build = run_script("build.py", str(G5_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G5_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g6":
                build = run_script("build.py", str(G6_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G6_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g7":
                build = run_script("build.py", str(G7_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G7_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g8":
                build = run_script("build.py", str(G8_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G8_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g9":
                build = run_script("build.py", str(G9_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G9_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            elif parsed.path == "/api/build-g10":
                build = run_script("build.py", str(G10_JOB))
                if build["returncode"] == 0:
                    check = run_script("check.py", str(G10_JOB))
                    result = {
                        "returncode": check["returncode"],
                        "output": build["output"] + "\n" + check["output"],
                    }
                else:
                    result = build
            else:
                first = run_script("make_endcard.py")
                if first["returncode"] == 0:
                    second = run_script("build.py", str(JOB_PATH))
                    result = {
                        "returncode": second["returncode"],
                        "output": first["output"] + "\n" + second["output"],
                    }
                else:
                    result = first
            self._json(200, result)
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": str(exc)})
        finally:
            OPERATION_LOCK.release()

    def _serve_media(self, relative: str) -> None:
        candidate = (ROOT / relative).resolve()
        if not any(candidate == root or candidate.is_relative_to(root)
                   for root in ALLOWED_MEDIA_ROOTS) or not candidate.is_file():
            self._json(404, {"error": "not found"})
            return
        length = candidate.stat().st_size
        if length == 0:
            self._send(200, b"", "application/octet-stream")
            return
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        start, end, status = 0, length - 1, 200
        range_header = self.headers.get("Range", "")
        if range_header.startswith("bytes="):
            spec = range_header[6:].split(",", 1)[0].strip()
            if "-" in spec:
                first, last = spec.split("-", 1)
                try:
                    start = int(first) if first else 0
                    end = int(last) if last else length - 1
                except ValueError:
                    self._json(416, {"error": "invalid range"})
                    return
                if start > end or start >= length:
                    self._json(416, {"error": "range not satisfiable"})
                    return
                end = min(end, length - 1)
                status = 206
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{length}")
        self.end_headers()
        try:
            with candidate.open("rb") as handle:
                handle.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = handle.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--job", default=str(DEFAULT_JOB))
    args = parser.parse_args()

    global JOB_PATH
    JOB_PATH = Path(args.job).resolve()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Creative Studio panel: http://{args.host}:{args.port}", flush=True)
    print(f"job: {JOB_PATH}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
