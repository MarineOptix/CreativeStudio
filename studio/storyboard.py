"""Editable vertical projects and non-destructive take selection."""
import hashlib
import json
import re
from uuid import uuid4

import openrouter_video as video


def revision(path):
    return hashlib.sha256(path.read_bytes() + b"\0" +
                          path.with_name("generation.json").read_bytes()).hexdigest()


def editable(job, plan):
    if not plan or job.get("status") != "draft" or job.get("overlays") or job.get("captions"):
        return False
    ids = [s["id"] for s in plan["scenes"]]
    return (bool(ids) and all(re.fullmatch(r"scene-[a-z0-9]+", i) for i in ids)
            and ids == [s["id"] for s in job["timeline"]]
            and all(s["kind"] == "video" and s["source"].startswith("generated/")
                    for s in job["timeline"])
            and job["format"]["width"] == 720 and job["format"]["height"] == 1280)


def inspect(path, job, plan):
    if not editable(job, plan):
        return None
    scenes = []
    for item, clip in zip(plan["scenes"], job["timeline"]):
        scenes.append(dict(id=item["id"], duration=item["duration"],
                           prompt=video.full_prompt(plan, item),
                           offset=clip.get("source_in", 0), transition=clip.get("transition", "cut"),
                           take=clip["source"].split("/")[-1]))
    voice = job.get("voiceover") or {}
    return dict(revision=revision(path), scenes=scenes, narration=voice.get("text", ""),
                audio=voice.get("file", "").split("/")[-1])


def choose(path, folder, name, suffix):
    if not isinstance(name, str) or not name or "/" in name or "\\" in name:
        raise ValueError("Неверное имя дубля")
    base = path.parent / folder
    if not any(p.name == name and p.is_file() and p.resolve().is_relative_to(path.parent.resolve())
               for p in base.glob("*" + suffix)):
        raise ValueError("Дубль не найден в проекте")
    return folder + "/" + name


def save(path, body):
    other = path.with_name("generation.json")
    job = json.loads(path.read_text(encoding="utf-8"))
    plan = video.load_plan(other)
    if not editable(job, plan) or body.get("revision") != revision(path):
        raise ValueError("Проект изменился или доступен только для просмотра. Обновите страницу.")
    rows = body.get("scenes")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise ValueError("Допустимо от 1 до 30 сцен")
    old = {s["id"]: s for s in plan["scenes"]}
    scenes, clips, seen, time = [], [], set(), 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Неверный формат сцены")
        code = row.get("id")
        if code is None:
            code = "scene-" + uuid4().hex[:12]
            scene = dict(id=code, target="generated/{id}-{resolution}.mp4")
        elif not isinstance(code, str) or code not in old or code in seen:
            raise ValueError("Неизвестная или повторная сцена")
        else:
            scene = old[code].copy()
        seen.add(code)
        seconds, prompt = row.get("duration"), row.get("prompt")
        if type(seconds) is not int or not 1 <= seconds <= 15:
            raise ValueError("Длительность сцены от 1 до 15 секунд")
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 20000:
            raise ValueError("Заполните промпт каждой сцены")
        scene["duration"] = seconds
        scene.setdefault("prompt", prompt.strip())
        scene["prompt_override"] = prompt.strip()
        scenes.append(scene)
        default = code + "-720p.mp4"
        take = row.get("take") or default
        source = "generated/" + default if take == default else choose(path, "generated", take, ".mp4")
        offset = row.get("offset", 0)
        transition = row.get("transition", "cut")
        if type(offset) not in (int, float) or not 0 <= offset <= 3600 or round(offset, 1) != offset:
            raise ValueError("Начало фрагмента задаётся в десятых долях секунды от 0 до 3600")
        if transition not in ("cut", "black", "white"):
            raise ValueError("Неизвестный переход")
        clips.append(dict(id=code, kind="video", start=time, end=time + seconds,
                          source=source, source_in=offset, source_out=offset + seconds, transition=transition,
                          crop=dict(x=0, y=0, w=720, h=1280)))
        time += seconds
    text = body.get("narration", "")
    if not isinstance(text, str) or len(text) > 4000:
        raise ValueError("Максимум 4000 символов озвучки")
    voice = dict(text=text.strip(), status="pending" if text.strip() else "silent")
    if body.get("audio"):
        voice.update(file=choose(path, "audio", body["audio"], ".wav"), status="ready")
    previous = job.get("voiceover") or {}
    if previous.get("scene_takes") and voice.get("file") == previous.get("file"):
        import voice_studio
        def timing(rows):
            return [(c["id"], c["start"], c["end"]) for c in rows]

        if timing(clips) == timing(job["timeline"]):
            voice = dict(previous, text=text.strip())
        else:
            voice = voice_studio.compose(path, clips, previous["scene_takes"])
            if text.strip() != previous.get("text", ""):
                voice["text"] = text.strip()
    job.update(timeline=clips, voiceover=voice)
    job["format"]["duration"] = time
    plan.update(scenes=scenes, preserve_takes=True)
    original = other.read_bytes()
    staged = []
    try:
        for dest, data in ((other, plan), (path, job)):
            tmp = dest.with_suffix(".story.tmp")
            staged.append(tmp)
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        staged[0].replace(other)
        try:
            staged[1].replace(path)
        except OSError:
            staged[0].write_bytes(original)
            staged[0].replace(other)
            raise
    finally:
        for tmp in staged:
            tmp.unlink(missing_ok=True)
    return {"duration": time, "count": len(scenes)}
