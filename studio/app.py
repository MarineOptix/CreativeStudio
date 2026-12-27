#!/usr/bin/env python3
"""Local browser panel for MarineOptix Creative Studio.

Loopback only. It shows the job, plays the built MP4, runs the local
build/check/endcard scripts, and quotes OpenRouter prices. Paid generation requires confirmation and a spending limit.

Usage:
    python studio/app.py --port 8765
"""

from __future__ import annotations

import argparse
import wave
import math
import video_catalog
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

import openrouter_video as ov
import workspace
import storyboard
import visuals
import image_studio
import voice_studio
import media_library
import budget
import audio_studio
import subtitles
import base64
import director
import key_store
import prompt_studio
import providers  # noqa: E402

DEFAULT_JOB = ROOT / "jobs" / "pilot-c-15s" / "job.json"

JOB_PATH = DEFAULT_JOB
OPERATION_LOCK = threading.Lock()
PROMPT_LOCK = OPERATION_LOCK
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


def catalog():
    root = ROOT / "jobs"
    return {p.parent.name: p for p in sorted(root.glob("*/job.json"))
            if p.is_file() and p.resolve().is_relative_to(root.resolve())}


def audio_seconds(path):
    """Measure readable PCM WAV takes without decoding an entire project."""
    try:
        with wave.open(str(path), "rb") as wav:
            frames = wav.getnframes()
            if frames < 1:
                return None
            wav.setpos(frames - 1)
            if len(wav.readframes(1)) != wav.getnchannels() * wav.getsampwidth():
                return None
            return frames / wav.getframerate()
    except (OSError, EOFError, ValueError, wave.Error, ZeroDivisionError):
        return None


def missing_inputs(path, job):
    sources = [item["source"] for group in ("timeline", "overlays")
               for item in job.get(group, []) if item.get("source")]
    sources.append((job.get("voiceover") or {}).get("file"))
    return [s for s in dict.fromkeys(sources) if s and not (path.parent / s).is_file()]


def plan_path(selected) -> Path:
    return selected.parent / "generation.json"


def quote_payload(live: bool, selected) -> dict:
    plan = providers.video_plan(selected)
    models, source, online = video_catalog.catalog(ov, live)
    defaults = plan.get("defaults", {})
    resolutions, comparisons = {}, {}
    for resolution in ov.RESOLUTIONS:
        costs, rows = {}, {}
        for scene in plan["scenes"]:
            request = ov.build_request(plan, scene, resolution, defaults.get("aspect_ratio", "9:16"),
                                       defaults.get("generate_audio", False))
            options = video_catalog.comparison(models, request)
            rows[scene["id"]] = options
            costs[scene["id"]] = options.get(request["model"], {}).get("cost")
        costs["total"] = None if None in costs.values() else round(sum(costs.values()), 8)
        resolutions[resolution], comparisons[resolution] = costs, rows
    return dict(models=models, source=source, online=online, comparisons=comparisons,
                default=defaults.get("resolution", "720p"), resolutions=resolutions,
                scenes=[dict(id=s["id"], model=s.get("model", plan["model"]),
                             duration=s["duration"]) for s in plan["scenes"]])


def select_video_model(selected, payload):
    plan = providers.video_plan(selected)
    if payload.get("revision") != storyboard.revision(selected):
        raise ValueError("Проект изменился. Обновите страницу.")
    scene = next((s for s in plan["scenes"] if s["id"] == payload.get("scene")), None)
    if not scene:
        raise ValueError("Сцена не найдена")
    defaults = plan.get("defaults", {})
    resolution = payload.get("resolution")
    if resolution not in ov.RESOLUTIONS or (storyboard.editable(load_json(selected), plan)
                                             and resolution != "720p"):
        raise ValueError("Выберите поддерживаемое разрешение")
    model = payload.get("model")
    models, _, _ = video_catalog.catalog(ov)
    if not isinstance(model, str) or model not in models:
        raise ValueError("Обновите каталог моделей")
    request = ov.build_request(plan, scene, resolution, defaults.get("aspect_ratio", "9:16"),
                               defaults.get("generate_audio", False))
    video_catalog.quote(models[model], request)
    scene["model"] = model
    path = plan_path(selected)
    tmp = path.with_suffix(".model.tmp")
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return {"model": model, "revision": storyboard.revision(selected)}


def visual_files(selected):
    items = visuals.library(selected.parent)
    for item in items:
        item["url"] = media_url(item.pop("path"))
        if image_studio.ORIGINAL.fullmatch(item["name"]):
            original = visuals.folder(selected.parent) / item["name"]
            if original.is_file() and not original.is_symlink():
                item["original"] = media_url(original)
    return items


def visual_action(selected, body):
    action = body.get("action")
    if action == "upload":
        encoded = body.get("image")
        if not isinstance(encoded, str):
            raise ValueError("Выберите файл")
        key = visuals.store(selected.parent, base64.b64decode(encoded, validate=True), body.get("name"))
        return {"id": key, "items": visual_files(selected)}
    path = plan_path(selected)
    if not path.is_file() or body.get("revision") != storyboard.revision(selected):
        raise ValueError("Обновите проект перед изменением сцены")
    plan = ov.load_plan(path)
    scene = next((s for s in plan["scenes"] if s["id"] == body.get("scene")), None)
    if scene is None:
        raise ValueError("Сцена не найдена")
    if action == "previous":
        job = load_json(selected)
        if not storyboard.editable(job, plan):
            raise ValueError("Для переноса кадра нужна редактируемая раскадровка")
        key = visuals.previous_frame(selected.parent, job, scene["id"])
        return {"id": key, "items": visual_files(selected)}
    if action != "assign":
        raise ValueError("Неизвестная операция")
    visuals.assign(path, plan, scene, body.get("selection"))
    return {"revision": storyboard.revision(selected), "selection": scene.get("visuals", {})}


def mixer_state(selected):
    mix, revision = audio_studio.read_mix(selected.parent)
    files = audio_studio.assets(selected.parent)
    for item in files:
        file = item.pop("path")
        item.update(url=media_url(file), seconds=audio_seconds(file))
    return dict(mix=mix, revision=revision, files=files)


def state_payload(selected=None) -> dict:
    selected = selected or JOB_PATH
    ov.load_local_env()
    job = load_json(selected)
    subtitle_state = subtitles.state(selected.parent, job)
    audio = subtitles.narration(selected.parent, job)
    subtitle_state.update(url=media_url(audio) if audio else "", seconds=audio_seconds(audio) if audio else None)
    brand_dir = ROOT / "brands" / job["brand"]
    brand = load_json(brand_dir / "brand.json")
    output = (selected.parent / job["output"]).resolve()
    sheet = output.with_name(output.stem + "-sheet.jpg")
    flag = (brand_dir / brand["assets"]["flag_3x2"]).resolve()
    plan_file = plan_path(selected)
    plan = ov.load_plan(plan_file) if plan_file.exists() else None
    if plan:
        for scene in plan["scenes"]:
            scene["display_prompt"] = ov.full_prompt(plan, scene)
            scene["has_override"] = bool((scene.get("prompt_override") or "").strip())
    ledger: list[dict] = []
    ledger_file = selected.parent / "generation-log" / "ledger.jsonl"
    if ledger_file.exists():
        for line in ledger_file.read_text(encoding="utf-8").splitlines():
            try:
                ledger.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    output_exists = output.exists()

    generated = []
    generated_dir = selected.parent / "generated"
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
        "visual_files": visual_files(selected),
        "storyboard": storyboard.inspect(selected, job, plan),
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
        "projects": list(catalog()),
        "library": workspace.manifests(ROOT, "jobs", "job.json"),
        "brands": workspace.brands(ROOT),
        "takes": [{"name": p.name, "url": media_url(p), "seconds": audio_seconds(p),
                   "speech": voice_studio.metadata(p)}
                  for p in sorted((selected.parent / "audio").glob("*.wav")) if p.is_file()],
        "selected": selected.parent.name,
        "missing": missing_inputs(selected, job),
        "sheet_url": media_url(sheet) if sheet.exists() else "",
        "timeline": job.get("timeline", []),
        "captions": subtitle_state["rows"],
        "subtitles": subtitle_state,
        "voiceover": job.get("voiceover"),
        "mixer": mixer_state(selected),
        "plan": plan,
        "video_revision": storyboard.revision(selected) if plan else None,
        "providers": providers.describe(selected),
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
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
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

    def select_job(self, parsed):
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if "job" not in query:
            return JOB_PATH
        selected = catalog().get(query["job"][0])
        if selected is None:
            self._json(404, {"error": "Unknown project"})
        return selected

    def key_request(self, write=False):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        origin = self.headers.get("Origin")
        if (self.client_address[0] != "127.0.0.1"
                or host not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or (write and (origin != "http://" + host
                               or self.headers.get_content_type() != "application/json"))):
            self._json(403, {"error": "Local panel only"})
            return
        if not OPERATION_LOCK.acquire(blocking=False):
            self._json(409, {"error": "Дождитесь завершения операции"})
            return
        try:
            if write:
                if not 0 < int(self.headers.get("Content-Length", 0)) <= 4096:
                    raise ValueError()
                self.server.keys.change(self._read_json())
            self._json(200, self.server.keys.status())
        except ValueError:
            self._json(400, {"error": "Проверьте сервис и формат ключа"})
        except Exception:
            self._json(500, {"error": "Ошибка хранилища Windows"})
        finally:
            OPERATION_LOCK.release()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/keys":
            return self.key_request()
        if parsed.path.startswith("/api/"):
            selected = self.select_job(parsed)
            if selected is None:
                return
        if parsed.path in ("/", "/index.html"):
            html = (ROOT / "studio" / "panel.html").read_text(encoding="utf-8")
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/state":
            try:
                self._json(200, state_payload(selected))
            except Exception as exc:  # noqa: BLE001
                self._json(500, {"error": str(exc)})
            return
        if parsed.path == "/api/budget":
            try:
                self._json(200, budget.summary(selected))
            except Exception:
                self._json(500, {"error": "Не удалось прочитать бюджет"})
            return
        if parsed.path == "/api/media-library":
            try:
                self._json(200, dict(selected=selected.parent.name, items=media_library.index(catalog(), media_url)))
            except (OSError, ValueError):
                self._json(409, {"error": "Файлы изменились. Обновите медиатеку."})
            return
        if parsed.path == "/api/subtitle-models":
            try:
                self._json(200, {"models": subtitles.catalog()})
            except Exception:
                self._json(502, {"error": "Тарифы Whisper недоступны"})
            return
        if parsed.path == "/api/voice-models":
            try:
                self._json(200, {"models": voice_studio.catalog()})
            except Exception:
                self._json(502, {"error": "Каталог голосов или тарифы OpenRouter недоступны"})
            return
        if parsed.path == "/api/image-models":
            try:
                ov.load_local_env()
                code = urllib.parse.parse_qs(parsed.query).get("model", [""])[0]
                self._json(200, image_studio.quote(code) if code else {"models": image_studio.catalog()})
            except Exception:
                self._json(502, {"error": "Каталог или тарифы OpenRouter недоступны"})
            return
        if parsed.path == "/api/text-models":
            try:
                self._json(200, {"models": prompt_studio.models()})
            except Exception:
                self._json(502, {"error": "Каталог недоступен. Введите ID вручную"})
            return
        if parsed.path == "/api/quote":
            query = urllib.parse.parse_qs(parsed.query)
            live = query.get("live", ["0"])[0] in ("1", "true", "yes")
            try:
                self._json(200, quote_payload(live, selected))
            except (ValueError, SystemExit) as exc:
                self._json(400, {"error": str(exc)})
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
        if parsed.path == "/api/keys":
            return self.key_request(write=True)
        selected = self.select_job(parsed)
        if selected is None:
            return
        if parsed.path in ("/api/providers", "/api/speech-preview", "/api/write", "/api/jobs", "/api/brands", "/api/storyboard", "/api/director", "/api/director-project", "/api/video-model", "/api/visuals", "/api/image-generate", "/api/voice-take", "/api/voice-assign", "/api/mixer", "/api/subtitles", "/api/media-reuse", "/api/budget"):
            if self.headers.get_content_type() != "application/json" or (
                    self.headers.get("Origin") and
                    self.headers["Origin"] != "http://" + self.headers.get("Host", "")):
                self._json(403, {"error": "Local JSON request required"})
                return
            if not OPERATION_LOCK.acquire(blocking=False):
                self._json(409, {"error": "Studio busy"})
                return
            try:
                if parsed.path in ("/api/visuals", "/api/image-generate", "/api/voice-take", "/api/voice-assign", "/api/mixer", "/api/subtitles", "/api/media-reuse", "/api/budget"):
                    if (self.client_address[0] != "127.0.0.1" or
                            self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}",
                                                             f"localhost:{self.server.server_port}")):
                        self._json(403, {"error": "Local panel only"})
                        return
                    if not 0 < int(self.headers.get("Content-Length", 0)) <= (23 if parsed.path == "/api/mixer" else 12) * 1024 * 1024:
                        raise ValueError("Слишком большой файл")
                payload = self._read_json()
                ov.load_local_env()
                if parsed.path in ("/api/jobs", "/api/brands", "/api/storyboard", "/api/director", "/api/director-project", "/api/video-model", "/api/visuals", "/api/image-generate", "/api/voice-take", "/api/voice-assign", "/api/mixer", "/api/subtitles", "/api/media-reuse", "/api/budget"):
                    if self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
                        self._json(403, {"error": "Local panel only"})
                        return
                    if parsed.path == "/api/budget":
                        self._json(200, budget.update(selected, payload))
                    elif parsed.path == "/api/media-reuse":
                        name = media_library.reuse(catalog(), selected, payload.get("id"))
                        self._json(200, dict(name=name))
                    elif parsed.path == "/api/subtitles":
                        try:
                            action = payload.get("action")
                            if action == "save":
                                result = subtitles.save(selected.parent, load_json(selected), payload)
                            elif action == "transcribe":
                                result = budget.run(selected, subtitles.transcribe, selected.parent, load_json(selected), payload)
                            else:
                                raise ValueError("Неизвестная операция")
                            self._json(200, result)
                        except ValueError:
                            raise
                        except Exception:
                            self._json(502, {"error": "Ошибка субтитров. После запроса проверьте расходы OpenRouter."})
                    elif parsed.path == "/api/mixer":
                        try:
                            result = budget.run(selected, audio_studio.action, selected, load_json(selected), payload)
                            if isinstance(result, bytes):
                                self._send(200, result, "audio/mpeg")
                            else:
                                self._json(200, dict(id=result, **mixer_state(selected)))
                        except ValueError:
                            raise
                        except SystemExit as exc:
                            self._json(400, {"error": str(exc)})
                        except Exception:
                            self._json(502, {"error": "Ошибка аудио. Проверьте файл и FFmpeg. После запроса Seed проверьте расходы перед повтором."})
                    elif parsed.path == "/api/voice-take":
                        try:
                            take = budget.run(selected, voice_studio.synthesize, selected, payload)
                            self._json(200, {"name": take.name, "url": media_url(take),
                                             "seconds": audio_seconds(take), "speech": voice_studio.metadata(take)})
                        except ValueError:
                            raise
                        except Exception:
                            self._json(502, {"error": "Не удалось получить WAV. Проверьте расходы OpenRouter перед повтором."})
                    elif parsed.path == "/api/voice-assign":
                        voice_studio.assign(selected, payload)
                        self._json(200, {"ok": True})
                    elif parsed.path == "/api/image-generate":
                        try:
                            result = budget.run(selected, image_studio.generate, selected, payload)
                        except RuntimeError as exc:
                            self._json(502, {"error": str(exc)})
                            return
                        result["original"] = media_url(result["original"])
                        result["items"] = visual_files(selected)
                        self._json(200, result)
                    elif parsed.path == "/api/visuals":
                        self._json(200, visual_action(selected, payload))
                    elif parsed.path == "/api/video-model":
                        self._json(200, select_video_model(selected, payload))
                    elif parsed.path == "/api/director":
                        try:
                            self._json(200, budget.run(selected, director.propose, payload))
                        except RuntimeError as exc:
                            self._json(502, {"error": str(exc)})
                    elif parsed.path == "/api/director-project":
                        times = director.timing(payload.get("duration"), payload.get("count"))
                        draft = director.validate(payload.get("plan"), times)
                        project = dict(id=payload.get("id"), name=payload.get("name"),
                                       brand=load_json(selected)["brand"], duration=5,
                                       prompt=draft["scenes"][0]["prompt"])
                        self._json(201, workspace.create(ROOT, "jobs", project, proposal=draft))
                    elif parsed.path == "/api/storyboard":
                        self._json(200, storyboard.save(selected, payload))
                    else:
                        self._json(201, workspace.create(ROOT, parsed.path.split("/")[-1], payload))
                elif parsed.path == "/api/write":
                    try:
                        self._json(200, budget.run(selected, prompt_studio.generate, payload))
                    except RuntimeError as exc:
                        self._json(502, {"error": str(exc)})
                elif parsed.path == "/api/providers":
                    providers.save(selected, payload)
                    self._json(200, providers.describe(selected))
                else:
                    file = budget.run(selected, providers.preview, selected, load_json(selected), payload)
                    self._json(200, {"url": media_url(file), "seconds": audio_seconds(file)})
            except (ValueError, SystemExit) as exc:
                self._json(400, {"error": str(exc)})
            except Exception:
                self._json(500, {"error": "Проверьте настройки, доступ к сервису и FFmpeg"})
            finally:
                OPERATION_LOCK.release()
            return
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
                plan = ov.save_scene_prompt(plan_path(selected), scene_id, prompt)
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
                if not math.isfinite(max_usd) or max_usd <= 0:
                    self._json(400, {"error": "max_usd должен быть больше нуля"})
                    return
                path = plan_path(selected)
                plan = providers.video_plan(selected)
                if storyboard.editable(load_json(selected), plan):
                    if resolution != "720p" or payload.get("revision") != storyboard.revision(selected):
                        raise ValueError("Для раскадровки обновите проект и выберите 720p")
                scene = ov.find_scene(plan, scene_id)
                defaults = plan.get("defaults", {})
                request = ov.build_request(
                    plan, scene, resolution,
                    defaults.get("aspect_ratio", "9:16"),
                    bool(defaults.get("generate_audio", False)),
                )
                if payload.get("model") != request["model"] or payload.get("revision") != storyboard.revision(selected):
                    raise ValueError("Параметры сцены изменились. Обновите проект.")
                models, _, _ = video_catalog.catalog(ov, refresh=True, strict=True)
                _, estimate_usd = video_catalog.quote(models.get(request["model"]), request)
                if payload.get("estimate") != estimate_usd:
                    raise ValueError("Тариф изменился. Обновите цены и подтвердите заново.")
                if max_usd + 1e-9 < estimate_usd:
                    self._json(400, {
                        "error": f"лимит ${max_usd:.2f} меньше оценки ${estimate_usd:.2f}"
                    })
                    return
                budget.run(selected, budget.begin, "Видео", request["model"], estimate_usd)
                ov.save_scene_prompt(path, scene_id, prompt)
                result = run_script(
                    "openrouter_video.py", "submit", str(path),
                    "--scene", scene_id, "--resolution", resolution,
                    "--max-usd", str(min(max_usd, estimate_usd)), "--confirm",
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
        if parsed.path not in ("/api/rebuild", "/api/check", "/api/endcard"):
            self._json(404, {"error": "not found"})
            return
        if not OPERATION_LOCK.acquire(blocking=False):
            self._json(409, {"error": "another local operation is already running"})
            return
        try:
            if parsed.path == "/api/check":
                result = run_script("check.py", str(selected))
            else:
                job = load_json(selected)
                missing = missing_inputs(selected, job)
                if parsed.path == "/api/endcard":
                    variant = job.get("endcard_variant")
                    if variant not in ("default", "b2b"):
                        self._json(400, {"error": "No endcard template configured"})
                        return
                    result = run_script("make_endcard.py", "--brand", job["brand"],
                                        "--variant", variant, "--out",
                                        str(selected.parent / "endcard.png"))
                    if result["returncode"]:
                        self._json(200, result)
                        return
                    missing = missing_inputs(selected, job)
                if missing:
                    self._json(422, {"error": "Missing inputs: " + ", ".join(missing)})
                    return
                result = run_script("build.py", str(selected))
                if not result["returncode"]:
                    check = run_script("check.py", str(selected))
                    result["output"] += "\n" + check["output"]
                    result["returncode"] = check["returncode"]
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
    if args.host not in ("localhost", "127.0.0.1"):
        parser.error("Use a loopback host")
    ov.load_local_env()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.keys = key_store.KeyStore()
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
