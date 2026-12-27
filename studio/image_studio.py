"""Text-to-image and optional image guidance via OpenRouter's dedicated images API."""
import base64
import hashlib
import io
import json
import math
import os
import re
from uuid import uuid4

import openrouter_video as ov
import visuals
from PIL import Image

API = ov.API_BASE + "/images"
ORIGINAL = re.compile(r"image-[a-f0-9]{12}\.(png|jpeg|webp)")
FIELDS = ("aspect_ratio", "resolution", "quality")


def call(method, suffix, payload=None):
    try:
        _, data = ov.http_json(method, API + suffix, key=os.getenv("OPENROUTER_API_KEY"),
                               payload=payload, timeout=180 if payload else 25)
        if isinstance(data, dict) and not data.get("error"):
            return data
    except ov.ApiError as exc:
        raise RuntimeError(f"OpenRouter HTTP {exc.status}. Проверьте модель, параметры и ключ.") from None
    except (OSError, RuntimeError, ValueError):
        pass
    raise RuntimeError("Нет корректного ответа OpenRouter")


def catalog():
    rows = call("GET", "/models").get("data") or []
    models = []
    for row in rows:
        code = row.get("id")
        if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.:-]+", code):
            continue
        if code.split("/")[1] in (".", ".."):
            continue
        params = dict(row.get("supported_parameters") or {})
        for item in row.get("output_modalities") or []:
            if isinstance(item, dict) and item.get("type") == "image":
                params.update(item.get("supported_parameters") or {})
        options = {}
        for field in FIELDS:
            spec = params.get(field)
            values = spec.get("values") if isinstance(spec, dict) else None
            if isinstance(values, list):
                options[field] = [v for v in values if isinstance(v, str)]
        refs = params.get("input_references") or {}
        for item in row.get("input_modalities") or []:
            if isinstance(item, dict) and item.get("type") == "image":
                refs = (item.get("supported_inputs") or {}).get("references") or refs
        limit = refs.get("max") if isinstance(refs, dict) else 0
        models.append(dict(id=code, name=row.get("name") or code, options=options,
                           reference=isinstance(limit, int) and limit >= 1))
    if not models:
        raise ValueError("Каталог изображений пуст")
    return sorted(models, key=lambda x:x["id"])


def quote(code):
    model = next((m for m in catalog() if m["id"] == code), None)
    if not model:
        raise ValueError("Обновите каталог изображений")
    result = call("GET", "/models/" + code + "/endpoints")
    endpoints = (result.get("data") or result).get("endpoints") or []
    prices = []
    for route in endpoints:
        lines = route.get("pricing") or []
        if not lines:
            raise ValueError("Поставщик не указал тариф")
        for line in lines:
            amount = line.get("cost_usd")
            if not line.get("unit") or not line.get("billable"):
                raise ValueError("Не указана единица тарифа")
            if isinstance(amount, bool) or not isinstance(amount, (int, float, str)) or not math.isfinite(float(amount)) or float(amount)<0:
                raise ValueError("Некорректный тариф")
            prices.append(dict(provider=route.get("provider_name") or route.get("provider_slug"),
                               billable=line.get("billable"), unit=line.get("unit"),
                               variant=line.get("variant"), usd=float(amount)))
    if not prices:
        raise ValueError("У модели нет опубликованных тарифов")
    prices.sort(key=lambda x: json.dumps(x, sort_keys=True))
    data = dict(model=model, prices=prices)
    data["revision"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return data


def generate(job, body):
    if body.get("confirm") is not True:
        raise ValueError("Подтвердите платную генерацию")
    if not os.getenv("OPENROUTER_API_KEY"):
        raise ValueError("Не задан OPENROUTER_API_KEY")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 6000:
        raise ValueError("Укажите промпт до 6000 символов")
    current = quote(body.get("model"))
    if current["revision"] != body.get("revision"):
        raise ValueError("Тариф или параметры изменились. Обновите цены и подтвердите заново.")
    model = current["model"]
    payload = dict(model=model["id"], prompt=prompt.strip(), n=1, response_format="b64_json")
    for field in FIELDS:
        value = body.get(field)
        if value:
            if value not in model["options"].get(field, []):
                raise ValueError("Модель не поддерживает выбранные параметры")
            payload[field] = value
    if body.get("reference"):
        if not model["reference"]:
            raise ValueError("Модель не поддерживает ориентиры")
        payload.update(visuals.inputs({"references":[body["reference"]]}, job.parent))
    import budget
    ticket = budget.begin("Изображение", model["id"])
    result = call("POST", "", payload)
    budget.finish(ticket, result)
    cost = (result.get("usage") or {}).get("cost")
    try:
        raw = base64.b64decode(result["data"][0]["b64_json"], validate=True)
        if not raw or len(raw)>32*1024*1024:
            raise ValueError()
        with Image.open(io.BytesIO(raw), formats=("PNG","JPEG","WEBP")) as img:
            if img.width*img.height > 24000000 or getattr(img, "is_animated", False):
                raise ValueError()
            ext = img.format.lower()
            size = img.size
            img.load()
        filename = "image-" + uuid4().hex[:12] + "." + ext
        original = visuals.folder(job.parent) / filename
        original.parent.mkdir(exist_ok=True)
        with original.open("xb") as out:
            out.write(raw)
    except (IndexError, KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError):
        raise RuntimeError("Не удалось сохранить ответ. Проверьте расход в OpenRouter перед повтором.") from None
    try:
        asset = visuals.store(job.parent, raw, filename, generated=True)
    except (ValueError, OSError):
        asset = None
    if asset:
        meta = visuals.folder(job.parent) / (asset + ".json")
        try:
            if not meta.is_symlink():
                info = json.loads(meta.read_text(encoding="utf-8"))
                if info.get("name") == filename:
                    info.update(model=model["id"], prompt=prompt.strip(), cost=cost)
                    meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        except (ValueError, OSError):
            pass
    return dict(id=asset, original=original, size=size, cost=cost, model=model["id"])
