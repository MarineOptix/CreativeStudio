"""Scene image assets. Keep pixels local until a confirmed video request."""
import base64
import hashlib
import io
import json
import re
import subprocess
import tempfile
from pathlib import Path

import build
from PIL import Image, ImageOps

LIMIT = 8 * 1024 * 1024
FRAMES = ("first_frame", "last_frame")


def folder(base):
    path = base / "references"
    if path.resolve().parent != base.resolve() or path.is_symlink():
        raise ValueError("Недопустимая папка изображений")
    return path


def asset(base, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Неверный ID изображения")
    path = folder(base) / (key + ".png")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Изображение отсутствует или недоступно")
    return path


def library(base):
    items = []
    for path in folder(base).glob("*.png"):
        try:
            path = asset(base, path.stem)
            meta = path.with_suffix(".json")
            if meta.is_symlink():
                continue
            info = json.loads(meta.read_text(encoding="utf-8"))
            items.append(dict(id=path.stem, name=info["name"], width=info["width"],
                              height=info["height"], path=path))
        except (ValueError, KeyError, OSError, TypeError):
            continue
    return sorted(items, key=lambda x: x["name"])


def store(base, raw, name, *, generated=False):
    if not 0 < len(raw) <= (4 * LIMIT if generated else LIMIT) or not isinstance(name, str):
        raise ValueError("Выберите изображение до 8 МБ")
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as img:
            if img.width * img.height > 24000000 or getattr(img, "is_animated", False):
                raise ValueError("Выберите статичное изображение до 24 Мп")
            image = ImageOps.exif_transpose(img).convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
            edge = 1400 if generated and image.mode == "RGBA" else (1600 if generated else 1920)
            image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            image.info.clear()
            buf = io.BytesIO()
            image.save(buf, format="PNG")
    except (OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("Не удалось прочитать PNG, JPEG или WebP") from None
    content = buf.getvalue()
    if len(content) > LIMIT:
        raise ValueError("Уменьшите разрешение изображения")
    key = hashlib.sha256(content).hexdigest()
    library_dir = folder(base)
    library_dir.mkdir(exist_ok=True)
    file = library_dir / (key + ".png")
    meta = file.with_suffix(".json")
    if file.is_symlink() or meta.is_symlink():
        raise ValueError("Неверный путь изображения")
    if not file.exists():
        file.write_bytes(content)
    if not meta.exists():
        meta.write_text(json.dumps(dict(name=Path(name).name[:100] or "Image",
                                        width=image.width, height=image.height)), encoding="utf-8")
    return key


def previous_frame(base, job, scene_id):
    entries = job["timeline"]
    index = next((i for i, row in enumerate(entries) if row["id"] == scene_id), 0)
    if index < 1:
        raise ValueError("Нет предыдущей сцены")
    row = entries[index-1]
    source = (base / row["source"]).resolve()
    if (row["kind"] != "video" or not source.is_file() or source.suffix.lower() != ".mp4"
            or not source.is_relative_to(base.resolve() / "generated")):
        raise ValueError("Сначала выберите и сохраните клип предыдущей сцены")
    fmt = job["format"]
    ffmpeg = build.find_ffmpeg()
    with tempfile.TemporaryDirectory() as tmp:
        segment = Path(tmp) / "cut.mp4"
        build.encode_video_segment(ffmpeg, row, segment, base, fmt["width"], fmt["height"], fmt["fps"])
        result = subprocess.run([ffmpeg, "-v", "error", "-sseof", "-1", "-i", str(segment),
                                 "-vf", "reverse", "-frames:v", "1", "-f", "image2pipe",
                                 "-c:v", "png", "pipe:1"], capture_output=True, timeout=60, check=True)
    return store(base, result.stdout, "Кадр · " + row["id"])


def validate(selection):
    if not isinstance(selection, dict) or set(selection) - {*FRAMES, "references"}:
        raise ValueError("Неверный набор изображений")
    refs = selection.get("references", [])
    if not isinstance(refs, list) or len(refs) > 4:
        raise ValueError("Допустимо до четырёх ориентиров")
    if refs and any(k in selection for k in FRAMES):
        raise ValueError("Выберите кадры или ориентиры")
    if "last_frame" in selection and "first_frame" not in selection:
        raise ValueError("Сначала укажите первый кадр")
    keys = [selection[k] for k in FRAMES if k in selection] + refs
    if not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) for k in keys):
        raise ValueError("Неверное изображение")
    if len(set(refs)) != len(refs):
        raise ValueError("Повторяющийся ориентир")
    return keys


def assign(plan_path, plan, scene, selection):
    if scene.get("frame_images") or scene.get("input_references"):
        raise ValueError("В этой сцене уже есть внешние изображения в плане")
    keys = validate(selection)
    for key in keys:
        asset(plan_path.parent, key)
    if keys:
        scene["visuals"] = selection
    else:
        scene.pop("visuals", None)
    temp = plan_path.with_suffix(".visuals.tmp")
    temp.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(plan_path)


def inputs(selection, base=None):
    """Quote with opaque IDs. Resolve to data URLs only immediately before POST."""
    validate(selection)
    def image(key):
        url = "local:" + key
        if base is not None:
            raw = asset(base, key).read_bytes()
            if hashlib.sha256(raw).hexdigest() != key:
                raise ValueError("Файл изображения изменён")
            url = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
        return {"type": "image_url", "image_url": {"url": url}}
    if selection.get("references"):
        return {"input_references": [image(key) for key in selection["references"]]}
    frames = [dict(image(selection[k]), frame_type=k) for k in FRAMES if k in selection]
    return {"frame_images": frames} if frames else {}
