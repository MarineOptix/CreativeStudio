"""OpenRouter video capabilities and per-scene quotes."""
import math
import time
from datetime import datetime, timezone

_cache = None


def catalog(api, refresh=False, strict=False):
    global _cache
    if not refresh and _cache and time.monotonic() - _cache[0] < 900:
        return _cache[1:]
    if refresh:
        try:
            _, result = api.http_json("GET", api.MODELS_URL, timeout=15)
            fields = ("name", "supported_durations", "supported_resolutions", "supported_aspect_ratios",
                      "supported_sizes", "generate_audio", "required_input_modalities",
                      "supported_frame_images", "pricing_skus", "input_modalities", "supported_input_references")
            models = {m["id"]: {k: m.get(k) for k in fields}
                      for m in result["data"] if isinstance(m, dict) and isinstance(m.get("id"), str)}
            for entry in models.values():
                entry.update(capabilities(entry))
            if not models:
                raise ValueError()
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            _cache = time.monotonic(), models, "OpenRouter · " + stamp, True
            return _cache[1:]
        except (RuntimeError, ValueError, OSError, TypeError, KeyError):
            if strict:
                raise ValueError("Каталог OpenRouter недоступен. Генерация отменена.") from None
            if _cache:
                _cache = _cache[0], _cache[1], _cache[2], False
                return _cache[1], "Нет связи · " + _cache[2], False
    return {api.MODEL_ID: dict(name="Grok Imagine Video 1.5 Lite",
            supported_durations=list(range(1, 16)), supported_resolutions=list(api.RESOLUTIONS),
            supported_aspect_ratios=list(api.ASPECT_RATIOS), generate_audio=True,
            pricing_skus=api.DEFAULT_PRICING)}, "Локальная оценка · 17.12.2026", False


def rate(skus, resolution, audio):
    if not isinstance(skus, dict):
        return None
    r = resolution.lower()
    mode = "with_audio" if audio else "without_audio"
    keys = [(f"duration_seconds_{mode}_{r}", 1), (f"duration_seconds_{r}_{mode}", 1),
            (f"cents_per_video_output_second_{r}_{mode}", 100),
            (f"cents_per_video_output_second_{mode}_{r}", 100)]
    if not any("with_audio" in k or "without_audio" in k for k in skus):
        keys.extend([(f"duration_seconds_{r}", 1), (f"per-video-second-{r}", 1),
                     (f"cents_per_video_output_second_{r}", 100),
                     ("duration_seconds", 1), ("per-video-second", 1)])
    else:
        keys.append((f"duration_seconds_{mode}", 1))
    for key, divisor in keys:
        if key in skus:
            try:
                value = float(skus[key]) / divisor
                return value if math.isfinite(value) and value > 0 else None
            except (TypeError, ValueError, OverflowError):
                return None
    return None


def capabilities(entry):
    frames = set(entry.get("supported_frame_images") or []) & {"first_frame", "last_frame"}
    refs = bool(entry.get("supported_input_references"))
    for item in entry.get("input_modalities") or []:
        if not isinstance(item, dict) or item.get("type") != "image":
            continue
        roles = ((item.get("supported_inputs") or {}).get("role") or {}).get("values") or []
        frames.update(set(roles) & {"first_frame", "last_frame"})
        refs = refs or bool(set(roles) & {"reference", "reference_image", "input_reference"})
    return {"supported_frame_images": sorted(frames), "references": refs}


def quote(entry, req):
    if not entry:
        raise ValueError("Нет модели в каталоге")
    res, audio = req["resolution"], req["generate_audio"]
    for field, value, label in (("supported_durations", req["duration"], "Длительность"),
                                ("supported_resolutions", res, "Разрешение"),
                                ("supported_aspect_ratios", req["aspect_ratio"], "Формат")):
        options = entry.get(field) or []
        if not isinstance(options, list) or str(value) not in map(str, options):
            raise ValueError(f"{label} {value} вне списка")
    if audio and entry.get("generate_audio") is not True:
        raise ValueError("Звук не подтверждён")
    frames = req.get("frame_images") or []
    refs = req.get("input_references") or []
    if frames and refs:
        raise ValueError("Выберите кадры или ориентиры")
    if frames or refs:
        features = capabilities(entry)
        if any(f.get("frame_type") not in features["supported_frame_images"] for f in frames):
            raise ValueError("Ключевые кадры не подтверждены")
        if refs and not features["references"]:
            raise ValueError("Ориентиры не подтверждены")
    supplied = {"text", "image"} if frames or refs else {"text"}
    if set(entry.get("required_input_modalities") or []) - supplied:
        raise ValueError("Нужны дополнительные входные материалы")
    skus = entry.get("pricing_skus") or {}
    unit = rate(skus, res, audio)
    if unit is None:
        raise ValueError("Нет однозначной цены за секунду")
    images = len(req.get("frame_images") or []) + len(req.get("input_references") or [])
    extra = 0
    if images:
        try:
            if "cents_per_image_input" in skus:
                extra = images * float(skus["cents_per_image_input"]) / 100
            elif "per-image-input" in skus:
                extra = images * float(skus["per-image-input"])
            else:
                raise KeyError("image rate")
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("Неизвестен тариф для изображений") from None
        if not math.isfinite(extra) or extra < 0:
            raise ValueError("Некорректный тариф изображений")
    return unit, round(unit * req["duration"] + extra, 9)


def comparison(models, req):
    rows = {}
    for model, entry in models.items():
        unit = rate(entry.get("pricing_skus"), req["resolution"], req["generate_audio"])
        try:
            _, cost = quote(entry, req)
            rows[model] = dict(unit=unit, cost=cost)
        except ValueError as exc:
            rows[model] = dict(unit=unit, error=str(exc))
    return rows
