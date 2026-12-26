"""Project media discovery and non-destructive reuse. Never accept client paths."""
import hashlib
import json
import re
import shutil
from uuid import uuid4

import visuals


def safe(base, path):
    return not path.is_symlink() and path.resolve() == base.resolve() / path.relative_to(base)


def metadata(base, path):
    try:
        if safe(base, path) and path.is_file() and path.stat().st_size <= 1024 * 1024:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def scan(projects):
    for project, manifest in projects.items():
        base = manifest.parent
        if base.is_symlink() or base.resolve().parent != base.parent.resolve():
            continue
        def entry(path, kind, name, info, history=False):
            stat = path.stat()
            key = f"{project}/{path.relative_to(base)}:{stat.st_size}:{stat.st_mtime_ns}"
            prompt = info.get("prompt") or info.get("input") or ""
            return dict(id=hashlib.sha256(key.encode()).hexdigest(), project=project,
                        kind=kind, name=str(name), path=path, timestamp=stat.st_mtime,
                        size=stat.st_size, model=str(info.get("model") or ""),
                        prompt=str(prompt)[:6000], voice=str(info.get("voice") or ""),
                        cost=info.get("cost"), history=history)

        logs = {}
        for file in (base / "generation-log").glob("*.json"):
            info = metadata(base, file)
            if not info.get("model"):
                continue
            name = str(info.get("downloaded") or info.get("target") or "").replace("\\", "/").split("/")[-1]
            record = entry(file, "log", name or file.stem, info, True)
            record.update(status=str(info.get("status", "")), estimate=info.get("estimate_usd"),
                          scene=str(info.get("scene", "")), submitted=str(info.get("submitted_at", "")))
            request = info.get("request")
            if isinstance(request, dict):
                record["prompt"] = str(request.get("prompt", ""))[:6000]
            yield record
            if name and record["timestamp"] > logs.get(name, {}).get("timestamp", 0):
                logs[name] = record

        for folder, pattern, kind in [("generated", "*.mp4", "video"), ("audio", "*.wav", "voice"),
                                      ("audio/layers", "*.wav", "sound"), ("references", "*.png", "image")]:
            directory = base / folder
            if not safe(base, directory):
                continue
            for file in directory.glob(pattern):
                if not safe(base, file) or not file.is_file():
                    continue
                info = metadata(base, file.with_suffix(".json"))
                name = file.name
                if kind == "image":
                    if not re.fullmatch("[a-f0-9]{64}", file.stem) or not info.get("name"):
                        continue
                    name = info["name"]
                if kind == "sound":
                    if not re.fullmatch("[a-f0-9]{32}", file.stem):
                        continue
                    label = file.with_suffix(".txt")
                    if safe(base, label) and label.is_file() and label.stat().st_size < 4096:
                        name = label.read_text(encoding="utf-8", errors="replace")
                if kind == "video":
                    info = logs.get(name, info)
                yield entry(file, kind, name, info, bool(info.get("model")) and kind != "video" and not info.get("origin"))


def index(projects, url):
    rows = []
    for item in scan(projects):
        path = item.pop("path")
        if item["kind"] != "log":
            item["url"] = url(path)
        rows.append(item)
    return sorted(rows, key=lambda x: x["timestamp"], reverse=True)


def reuse(projects, selected, key):
    item = next((i for i in scan(projects) if i["id"] == key), None)
    if not item or item["kind"] == "log" or projects[item["project"]] == selected:
        raise ValueError("Выберите доступный материал другого проекта")
    src, base, kind = item["path"], selected.parent, item["kind"]
    if kind == "image":
        if src.stat().st_size > visuals.LIMIT:
            raise ValueError("Слишком большой референс")
        raw = src.read_bytes()
        if hashlib.sha256(raw).hexdigest() != src.stem:
            raise ValueError("Изображение изменилось")
        return visuals.store(base, raw, item["name"], generated=True)
    folder = base / {"video": "generated", "voice": "audio", "sound": "audio/layers"}[kind]
    if not safe(base, folder):
        raise ValueError("Недопустимый каталог")
    folder.mkdir(parents=True, exist_ok=True)
    prefix = "tts-" if kind == "voice" and src.name.startswith("tts-") and item["model"] else ""
    if kind == "video" and any(size in src.name for size in ("480p", "1080p")):
        raise ValueError("Для монтажа в черновике нужен дубль 720p")
    target = folder / (prefix + uuid4().hex + src.suffix)
    written = []
    try:
        with src.open("rb") as source, target.open("xb") as dest:
            written.append(target)
            shutil.copyfileobj(source, dest)
        if kind == "sound":
            label = target.with_suffix(".txt")
            with label.open("x", encoding="utf-8") as out:
                written.append(label)
                out.write(item["name"][:120])
        if item["model"]:
            meta = target.with_suffix(".json")
            with meta.open("x", encoding="utf-8") as out:
                written.append(meta)
                json.dump(dict(model=item["model"], input=item["prompt"], voice=item["voice"],
                               origin=item["project"]), out)
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return target.name
