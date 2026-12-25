"""Local multi-track mixer. Preview and export share the same FFmpeg graph."""
import base64
import hashlib
import json
import math
import re
import subprocess
import wave
from uuid import uuid4

import build
import voice_studio

SEED = "bytedance-seed/seed-audio-1-5"
DEFAULT = {"voice": 100, "tracks": []}


def directory(base):
    path = base / "audio" / "layers"
    if path.parent.is_symlink() or path.is_symlink() or path.resolve().parent.parent != base.resolve():
        raise ValueError("Недопустимый путь аудио")
    return path


def read_mix(base):
    file = directory(base) / "mixer.json"
    if file.is_symlink():
        raise ValueError("Недопустимый путь микшера")
    raw = file.read_bytes() if file.is_file() else b""
    return json.loads(raw) if raw else DEFAULT, hashlib.sha256(raw).hexdigest()


def assets(base):
    folder = directory(base)
    result = []
    for path in sorted(folder.glob("*.wav")):
        if path.is_symlink() or not re.fullmatch("[a-f0-9]{32}", path.stem):
            continue
        label = path.with_suffix(".txt")
        name = label.read_text(encoding="utf-8") if label.is_file() and not label.is_symlink() else path.stem
        result.append(dict(id=path.stem, name=name, path=path))
    return result


def import_file(base, body):
    name = body.get("name")
    if not isinstance(name, str) or not name.lower().endswith((".wav", ".mp3")):
        raise ValueError("Выберите WAV или MP3")
    raw = base64.b64decode(body.get("data", ""), validate=True)
    if not 0 < len(raw) <= 16 * 1024 * 1024:
        raise ValueError("Допустимый размер файла до 16 МБ")
    folder = directory(base)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (uuid4().hex + ".wav")
    try:
        subprocess.run([build.find_ffmpeg(), "-nostdin", "-v", "error", "-f", name[-3:].lower(),
                        "-i", "pipe:0", "-t", "451", "-vn", "-ar", "48000", "-ac", "2",
                        "-c:a", "pcm_s16le", "-n", str(file)], input=raw, timeout=60,
                       capture_output=True, check=True)
        with wave.open(str(file)) as wav:
            if not 0 < wav.getnframes() <= 450 * wav.getframerate():
                raise ValueError("Длина дорожки должна быть от 0 до 450 секунд")
        file.with_suffix(".txt").write_text(name[:120], encoding="utf-8")
    except Exception:
        file.unlink(missing_ok=True)
        raise
    return file.stem


def number(value, maximum):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError("Проверьте время и громкость дорожек")
    return value


def validate(base, mix, duration):
    if not isinstance(mix, dict) or set(mix) != {"voice", "tracks"}:
        raise ValueError("Неверные настройки микшера")
    number(mix["voice"], 150)
    rows = mix["tracks"]
    if not isinstance(rows, list) or len(rows) > 9:
        raise ValueError("Допустимо до девяти дорожек")
    known = {a["id"] for a in assets(base)}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "start", "volume", "loop", "fade"}:
            raise ValueError("Неверная дорожка")
        if not isinstance(row["id"], str) or row["id"] not in known or type(row["loop"]) is not bool:
            raise ValueError("Выберите аудиофайл из проекта")
        if number(row["start"], duration) >= duration:
            raise ValueError("Начало дорожки должно быть раньше конца ролика")
        number(row["volume"], 150)
        number(row["fade"], 10)


def filters(base, job, mix, audio_index=0):
    duration = float(job["format"]["duration"])
    inputs = []
    validate(base, mix, duration)
    voice = job.get("voiceover") or {}
    voice_file = voice.get("file")
    if voice_file:
        voice_path = build.resolve(base, voice_file)
        if not voice_path.exists():
            raise SystemExit(f"Missing voiceover file: {voice_path}")
        inputs += ["-i", str(voice_path)]
        audio_filter = (
            f"[{audio_index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad=whole_dur={duration},atrim=0:{duration},"
            "asetpts=PTS-STARTPTS[aout]"
        )
    else:
        inputs += [
            "-f", "lavfi", "-t", f"{duration}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        ]
        audio_filter = f"[{audio_index}:a]atrim=0:{duration},asetpts=PTS-STARTPTS[aout]"

    if mix != DEFAULT:
        parts = [audio_filter.replace("[aout]", f",volume={mix['voice']/100}[speech]")]
        labels = "[speech]"
        for i, row in enumerate(mix["tracks"], 1):
            if row["loop"]:
                inputs += ["-stream_loop", "-1"]
            inputs += ["-i", str(directory(base) / (row["id"] + ".wav"))]
            length = duration - row["start"]
            if not row["loop"]:
                with wave.open(inputs[-1]) as wav:
                    length = min(length, wav.getnframes() / wav.getframerate())
            fade = min(length / 2, row["fade"])
            effect = f"afade=t=in:d={fade},afade=t=out:st={length-fade}:d={fade}," if fade else ""
            delay = round(row["start"] * 1000)
            parts.append(f"[{audio_index+i}:a]aresample=48000,atrim=duration={length},"
                         f"asetpts=PTS-STARTPTS,volume={row['volume']/100},{effect}"
                         f"adelay={delay}:all=1[layer{i}]")
            labels += f"[layer{i}]"
        parts.append(labels + f"amix=inputs={len(parts)}:duration=first:normalize=0,"
                     "alimiter=limit=0.95:level=0:latency=1,asetpts=PTS-STARTPTS[aout]")
        audio_filter = ";".join(parts)
    fade_out = float(job.get("audio_fade_out", 0) or 0)
    if fade_out > 0:
        fade_start = max(0.0, duration - fade_out)
        audio_filter = audio_filter.replace(
            "asetpts=PTS-STARTPTS[aout]",
            f"afade=t=out:st={fade_start:.3f}:d={fade_out:.3f},asetpts=PTS-STARTPTS[aout]",
        )

    return inputs, audio_filter


def action(path, job, body):
    base = path.parent
    mode = body.get("action")
    if mode == "import":
        return import_file(base, body)
    if mode == "generate":
        if body.get("model") != SEED:
            raise ValueError("Выберите Seed Audio 1.5")
        folder = directory(base)
        folder.mkdir(parents=True, exist_ok=True)
        request = {k: body.get(k) for k in ("model", "text", "revision", "confirm")}
        generated = voice_studio.synthesize(path, request, layer=True)
        file = folder / (uuid4().hex + ".wav")
        generated.replace(file)
        file.with_suffix(".txt").write_text("Seed · " + body["text"][:90], encoding="utf-8")
        generated.with_suffix(".json").replace(file.with_suffix(".json"))
        return file.stem
    mix = body.get("mix")
    if read_mix(base)[1] != body.get("revision"):
        raise ValueError("Микс изменён в другой вкладке. Обновите страницу.")
    validate(base, mix, job["format"]["duration"])
    if mode == "save":
        folder = directory(base)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / (uuid4().hex + ".tmp")
        tmp.write_text(json.dumps(mix, allow_nan=False), encoding="utf-8")
        tmp.replace(folder / "mixer.json")
        return None
    if mode == "preview":
        inputs, graph = filters(base, job, mix)
        return subprocess.run([build.find_ffmpeg(), "-nostdin", "-v", "error", *inputs,
                               "-filter_complex", graph, "-map", "[aout]", "-b:a", "160k",
                               "-f", "mp3", "pipe:1"], capture_output=True,
                              check=True, timeout=90).stdout
    raise ValueError("Неизвестная операция микшера")
