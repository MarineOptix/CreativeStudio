"""OpenRouter speech discovery, single-request synthesis and local narration takes."""
import hashlib
import json
import math
import os
import re
import subprocess
import urllib.request
import wave
from uuid import uuid4

import build
import openrouter_video as ov

RATE = 24000
TAKE = re.compile(r"tts-[0-9a-f]{32}\.wav")


def catalog():
    def get(path):
        return ov.http_json("GET", ov.API_BASE + path, timeout=25)[1]["data"]

    prices = {m["id"]: m.get("pricing") for m in get("/models?output_modalities=speech")}
    result = []
    for m in get("/audio/speech/models"):
        code = m["id"]
        output = next((o for o in m.get("output_modalities", []) if o["type"] == "speech"), {})
        params = output.get("supported_parameters", {})
        if "mp3" not in params.get("response_format", {}).get("values", []):
            continue
        price = prices.get(code) or {}
        try:
            char, second = float(price["prompt"]), float(price["completion"])
        except (ValueError, KeyError, TypeError):
            continue
        if not all(math.isfinite(x) and x >= 0 for x in (char, second)):
            continue
        speed = params.get("speed") or {}
        limits = [i.get("max_characters") for i in m.get("input_modalities", []) if i["type"] == "text"]
        model = dict(id=code, name=m.get("name") or code, char=char, second=second,
                     voices=params.get("voice", {}).get("values", []),
                     languages=output.get("languages") or [],
                     limit=min([4000] + [n for n in limits if isinstance(n, int) and n > 0]),
                     instructions=bool(params.get("instructions")),
                     speed=[speed["min"], speed["max"]] if "min" in speed and "max" in speed else None)
        model["revision"] = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()
        result.append(model)
    if not result:
        raise ValueError("Нет моделей MP3 с опубликованными тарифами")
    return sorted(result, key=lambda m: m["id"])


def folder(path):
    dest = path.parent / "audio"
    if dest.is_symlink() or dest.resolve().parent != path.parent.resolve():
        raise ValueError("Недопустимый каталог озвучки")
    dest.mkdir(exist_ok=True)
    return dest


def synthesize(path, body, *, layer=False):
    key = os.getenv("OPENROUTER_API_KEY")
    if body.get("confirm") is not True or not key:
        raise ValueError("Нужны ключ OpenRouter и подтверждение")
    model = next((m for m in catalog() if m["id"] == body.get("model")), None)
    if not model or model["revision"] != body.get("revision"):
        raise ValueError("Тариф или параметры изменились. Обновите каталог.")
    text = body.get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= model["limit"]:
        raise ValueError("Проверьте длину текста")
    payload = dict(model=model["id"], input=text.strip(), response_format="mp3")
    voice = body.get("voice")
    if (model["voices"] and not layer) or voice:
        if voice not in model["voices"]:
            raise ValueError("Выберите голос из каталога")
        payload["voice"] = voice
    speed = body.get("speed")
    if speed is not None:
        bounds = model["speed"]
        if not bounds or type(speed) not in (int, float) or not bounds[0] <= speed <= bounds[1]:
            raise ValueError("Проверьте скорость")
        payload["speed"] = speed
    note = body.get("instructions")
    if note:
        if not model["instructions"] or not isinstance(note, str) or len(note) > 500:
            raise ValueError("Проверьте инструкции")
        payload["instructions"] = note
    ffmpeg = build.find_ffmpeg()
    target = folder(path) / ("tts-" + uuid4().hex + ".wav")
    req = urllib.request.Request(ov.API_BASE + "/audio/speech", json.dumps(payload).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    import budget
    estimate = model["char"] * len(payload["input"]) if not model["second"] else None
    budget.begin("Звук" if layer else "Озвучка", model["id"], estimate)
    with urllib.request.urlopen(req, timeout=180) as response:
        raw = response.read(32 * 1024 * 1024 + 1)
    if not 0 < len(raw) <= 32 * 1024 * 1024:
        raise RuntimeError("Invalid audio")
    try:
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "mp3", "-i", "pipe:0",
                        "-ac", "2" if layer else "1", "-ar", "48000" if layer else str(RATE), "-c:a", "pcm_s16le", "-n", str(target)],
                       input=raw, timeout=60, check=True, capture_output=True)
        with wave.open(str(target)) as wav:
            if wav.getnframes() == 0:
                raise RuntimeError("Empty audio")
        target.with_suffix(".json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


def metadata(file):
    if not TAKE.fullmatch(file.name):
        return None
    meta = file.with_suffix(".json")
    if meta.is_symlink() or file.is_symlink() or file.parent.is_symlink():
        return None
    try:
        return json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compose(path, clips, choices):
    """Align takes to scene starts, with silence for unassigned scenes."""
    base = folder(path)
    target = base / ("mix-" + uuid4().hex + ".wav")
    script = []
    kept = {}
    try:
        with wave.open(str(target), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for clip in clips:
                count = round((clip["end"] - clip["start"]) * RATE)
                if not 0 < count <= RATE * 15:
                    raise ValueError("Неверная длительность сцены")
                name = choices.get(clip["id"])
                data = b""
                if name:
                    if not TAKE.fullmatch(name) or not (info := metadata(base / name)):
                        raise ValueError("Дубль не найден")
                    with wave.open(str(base / name)) as wav:
                        if wav.getparams()[:3] != (1, 2, RATE) or wav.getnframes() > count:
                            raise ValueError("Дубль не помещается в сцену " + clip["id"])
                        data = wav.readframes(count)
                    script.append(info["input"])
                    kept[clip["id"]] = name
                out.writeframes(data.ljust(count * 2, b"\0"))
        if not kept:
            target.unlink()
            return dict(text="", status="silent")
        if len("\n".join(script)) > 4000:
            raise ValueError("Общий текст озвучки превышает 4000 символов")
        return dict(file="audio/" + target.name, status="ready", scene_takes=kept,
                    text="\n".join(script))
    except Exception:
        target.unlink(missing_ok=True)
        raise


def assign(path, body):
    import storyboard

    job = json.loads(path.read_text(encoding="utf-8"))
    if not path.with_name("generation.json").is_file() or not storyboard.editable(
            job, ov.load_plan(path.with_name("generation.json"))) or body.get("revision") != storyboard.revision(path):
        raise ValueError("Обновите редактируемый черновик")
    name, scene = body.get("name"), body.get("scene")
    if not isinstance(name, str) or not TAKE.fullmatch(name):
        raise ValueError("Неверный дубль")
    file = folder(path) / name
    info = metadata(file)
    if not info or not file.is_file():
        raise ValueError("Дубль недоступен")
    if scene:
        if scene not in [c["id"] for c in job["timeline"]]:
            raise ValueError("Сцена недоступна")
        choices = dict((job.get("voiceover") or {}).get("scene_takes", {}))
        choices[scene] = name
        job["voiceover"] = compose(path, job["timeline"], choices)
    else:
        with wave.open(str(file)) as wav:
            if wav.getnframes() > wav.getframerate() * job["format"]["duration"]:
                raise ValueError("Дубль длиннее ролика")
        job["voiceover"] = dict(file="audio/" + name, status="ready", text=info["input"])
    tmp = path.with_name(uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
