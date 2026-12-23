"""Local campaign manifests. Publish complete directories without overwriting existing work."""
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from openrouter_video import MODEL_ID


def field(body, key, limit, required=True):
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Проверьте поле {key} (до {limit} символов)")
    return value.strip()


def slug(body, key):
    value = field(body, key, 48)
    if not re.fullmatch("[a-z0-9][a-z0-9-]*", value) or re.fullmatch(
            "con|prn|aux|nul|com[0-9]|lpt[0-9]", value):
        raise ValueError("ID должен содержать латинские строчные буквы, цифры или дефис")
    return value


def manifests(root, kind, filename):
    records = []
    for path in sorted((root / kind).glob("*/" + filename)):
        if not path.resolve().is_relative_to((root / kind).resolve()):
            continue
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            records.append(dict(id=path.parent.name, name=item.get("title") or item.get("name"),
                                brand=item.get("brand"), domain=item.get("domain")))
        except (ValueError, OSError, AttributeError):
            continue
    return records


def brands(root):
    return manifests(root, "brands", "brand.json")


def create(root, kind, body, *, proposal=None):
    code = slug(body, "id")
    name = field(body, "name", 100)
    parent = root / kind
    target = parent / code
    if target.exists():
        raise ValueError("Этот ID уже занят")
    if kind == "brands":
        domain = field(body, "domain", 120, False)
        color = field(body, "color", 7)
        if not re.fullmatch("#[0-9a-fA-F]{6}", color):
            raise ValueError("Укажите цвет в формате #RRGGBB")
        files = {"brand.json": dict(id=code, name=name, domain=domain,
                 colors=dict(signal_blue=color, dark="#111827", yellow="#F6C33B", white="#FFFFFF"),
                 assets={"flag_3x2": "assets/flag.png"},
                 endcard=dict(title=name, subtitle="", cta="", url=domain))}
    elif kind == "jobs":
        brand = slug(body, "brand")
        if brand not in {b["id"] for b in brands(root)}:
            raise ValueError("Выберите существующий бренд")
        duration = body.get("duration")
        if type(duration) is not int or duration not in (5, 10, 15):
            raise ValueError("Выберите 5, 10 или 15 секунд")
        output = root / "output" / (code + ".mp4")
        if output.exists():
            raise ValueError("Файл экспорта уже существует, выберите другой ID")
        for path in parent.glob("*/job.json"):
            if (path.parent / json.loads(path.read_text(encoding="utf-8"))["output"]).resolve() == output.resolve():
                raise ValueError("Имя экспорта уже используется")
        prompt = field(body, "prompt", 6000)
        narration = field(body, "narration", 1500, False)
        scene = dict(id="scene-01", kind="video", start=0, end=duration,
                     source="generated/scene-01-720p.mp4", source_in=0, source_out=duration,
                     crop=dict(x=0, y=0, w=720, h=1280))
        files = {
            "job.json": dict(id=code, brand=brand, title=name, status="draft",
                             format=dict(width=720, height=1280, fps=25, duration=duration),
                             output=f"../../output/{code}.mp4", timeline=[scene], captions=[],
                             voiceover=dict(text=narration, status="pending" if narration else "silent")),
            "generation.json": dict(job=code, preserve_takes=True, model=MODEL_ID, common_block="Vertical 9:16.",
                                    defaults=dict(resolution="720p", aspect_ratio="9:16", generate_audio=False),
                                    scenes=[dict(id="scene-01", duration=duration, prompt=prompt,
                                                 target="generated/{id}-{resolution}.mp4")])}
    else:
        raise ValueError("Unknown resource")
    parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "new"
        stage.mkdir()
        for filename, data in files.items():
            (stage / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if proposal is not None:
            import storyboard
            path = stage / "job.json"
            storyboard.save(path, dict(revision=storyboard.revision(path),
                                       scenes=proposal["scenes"], narration=proposal["narration"]))
            (stage / "script.txt").write_text(proposal["script"], encoding="utf-8")
        stage.rename(target)
    return {"id": code, "name": name}
