"""Timed captions for a project. Only a confirmed request sends narration."""
import base64
import hashlib
import json
import math
import os
import wave
from uuid import uuid4

import openrouter_video as ov

MODELS = {"openai/whisper-1", "openai/whisper-large-v3", "openai/whisper-large-v3-turbo"}
STYLE = {"size": 40, "position": "lower", "color": "white"}


def catalog():
    data = ov.http_json("GET", ov.API_BASE + "/models?output_modalities=transcription", timeout=25)[1]
    result = []
    for model in data["data"]:
        if model.get("id") not in MODELS:
            continue
        try:
            price = model["pricing"]
            rate = float(price["prompt"])
            if math.isfinite(rate) and rate >= 0 and float(price["completion"]) == 0:
                result.append(dict(id=model["id"], rate=rate))
        except (KeyError, TypeError, ValueError):
            continue
    if not result:
        raise ValueError("Нет моделей Whisper с тарифом за секунду")
    return result


def file_path(base):
    folder = base / "audio"
    file = folder / "subtitles.json"
    if folder.is_symlink() or folder.resolve().parent != base.resolve() or file.is_symlink():
        raise ValueError("Недопустимый путь субтитров")
    return file


def narration(base, job):
    name = (job.get("voiceover") or {}).get("file")
    if not name or not name.lower().endswith(".wav"):
        return None
    path = base / name
    if (path.is_symlink() or not path.is_file() or path.resolve().parent != (base.resolve() / "audio")
            or path.stat().st_size > 24 * 1024 * 1024):
        return None
    return path


def state(base, job):
    file = file_path(base)
    raw = file.read_bytes() if file.exists() else b""
    saved = json.loads(raw) if raw else {}
    path = narration(base, job)
    fingerprint = hashlib.sha256(path.read_bytes()).hexdigest() if path else None
    source = [job.get("format", {}).get("duration", 0), (job.get("voiceover") or {}).get("file"), fingerprint]
    revision = hashlib.sha256(raw + json.dumps([source, job.get("captions")]).encode()).hexdigest()
    return dict(rows=saved.get("rows", job.get("captions") or []), style=saved.get("style", STYLE),
                revision=revision, source=source, stale=bool(saved and saved["source"] != source))


def validate(rows, style, duration):
    if (not isinstance(style, dict) or style.get("size") not in (32, 40, 48)
            or style.get("position") not in ("upper", "middle", "lower")
            or style.get("color") not in ("white", "yellow")):
        raise ValueError("Проверьте оформление")
    if not isinstance(rows, list) or len(rows) > 80:
        raise ValueError("Допустимо до 80 реплик")
    last = 0
    clean = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("Недопустимая реплика")
        a, b, text = row.get("start"), row.get("end"), row.get("text")
        if (not all(type(t) in (float, int) and math.isfinite(t) for t in (a, b))
                or not last <= a < b <= duration or round(b * 1000) <= round(a * 1000)
                or not isinstance(text, str) or not 1 <= len(text.strip()) <= 240):
            raise ValueError(f"Реплика {i}. Проверьте текст, порядок и границы времени.")
        clean.append(dict(start=a, end=b, text=" ".join(text.split())))
        last = b
    return clean


def save(base, job, body):
    current = state(base, job)
    if body.get("revision") != current["revision"]:
        raise ValueError("Озвучка или субтитры изменились. Обновите страницу.")
    style = body.get("style")
    rows = validate(body.get("rows"), style, job["format"]["duration"])
    file = file_path(base)
    file.parent.mkdir(exist_ok=True)
    tmp = file.with_name(uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(dict(rows=rows, style=style, source=current["source"]),
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(file)
    finally:
        tmp.unlink(missing_ok=True)
    return state(base, job)


def for_render(base, job):
    if not file_path(base).exists():
        return job.get("captions", []), None
    current = state(base, job)
    if current["stale"] and current["rows"]:
        raise ValueError("Проверьте и сохраните субтитры после изменения озвучки или длительности")
    return validate(current["rows"], current["style"], job["format"]["duration"]), current["style"]


def transcribe(base, job, body):
    key = os.getenv("OPENROUTER_API_KEY")
    if not key or body.get("confirm") is not True:
        raise ValueError("Нужны ключ и подтверждение отправки озвучки")
    current = state(base, job)
    path = narration(base, job)
    if not path or current["revision"] != body.get("revision"):
        raise ValueError("Обновите страницу и проверьте назначенную озвучку")
    with wave.open(str(path)) as wav:
        if not 0 < wav.getnframes() <= wav.getframerate() * 450:
            raise ValueError("Проверьте длительность WAV")
    model = next((m for m in catalog() if m["id"] == body.get("model")), None)
    if not model or model["rate"] != body.get("rate"):
        raise ValueError("Обновите тариф и подтвердите запрос заново")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != current["source"][2]:
        raise ValueError("Аудиофайл изменился")
    payload = dict(model=model["id"], response_format="verbose_json", timestamp_granularities=["segment"],
                   input_audio=dict(format="wav", data=base64.b64encode(raw).decode()))
    if body.get("language"):
        if body["language"] not in ("ru", "en", "es", "de", "fr", "it", "pt", "hi", "id"):
            raise ValueError("Недопустимый язык")
        payload["language"] = body["language"]
    import budget
    with wave.open(str(path)) as wav:
        estimate = wav.getnframes() / wav.getframerate() * model["rate"]
    ticket = budget.begin("Субтитры", model["id"], estimate)
    _, data = ov.http_json("POST", ov.API_BASE + "/audio/transcriptions", key, payload, timeout=100)
    budget.finish(ticket, data)
    rows = []
    duration = job["format"]["duration"]
    for part in data.get("segments") or []:
        start = max(rows[-1]["end"] if rows else 0, round(float(part["start"]), 3))
        end = min(duration, round(float(part["end"]), 3))
        text = part["text"].strip()
        if start < end and text:
            rows.append(dict(start=start, end=end, text=text))
    if not rows:
        raise ValueError("Нет временных меток в пределах ролика. Проверьте расходы перед повтором.")
    return dict(rows=rows, cost=(data.get("usage") or {}).get("cost"))
