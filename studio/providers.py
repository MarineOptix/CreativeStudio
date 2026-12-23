"""Project-specific provider selection. Credentials stay in the environment."""
import json
import os
from uuid import uuid4

import openrouter_video as video
import gemini_tts as speech


# Only expose models supported by the adapter and its pricing logic.
OPTIONS = {
    "prompt": {"manual": "Вручную", "template": "Локальный шаблон сцены"},
    "speech": {"off": "Отключено", "gemini": "Gemini · " + speech.DEFAULT_MODEL},
    "video": {"off": "Отключено", "openrouter": "OpenRouter · " + video.MODEL_ID},
    "voice": {name: name for name in ("Kore", "Puck", "Aoede", "Charon")},
}
DEFAULTS = dict(prompt="manual", speech="gemini", video="openrouter", voice="Kore")


def validate(settings):
    if not isinstance(settings, dict) or settings.keys() != OPTIONS.keys():
        raise ValueError("Invalid provider settings")
    for stage, value in settings.items():
        if not isinstance(value, str) or value not in OPTIONS[stage]:
            raise ValueError(f"Unknown option for {stage}")
    return settings


def read(job):
    path = job.with_name("providers.local.json")
    if not path.exists():
        return DEFAULTS.copy()
    return validate(json.loads(path.read_text(encoding="utf-8")))


def save(job, settings):
    validate(settings)
    path = job.with_name("providers.local.json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    tmp.replace(path)


def describe(job):
    return {"options": OPTIONS, "settings": read(job),
            "keys": {"openrouter": bool(os.getenv("OPENROUTER_API_KEY")),
                     "gemini": bool(os.getenv("GEMINI_API_KEY"))}}


def video_plan(job):
    if read(job)["video"] != "openrouter":
        raise ValueError("Видеогенерация отключена")
    path = job.with_name("generation.json")
    if not path.is_file():
        raise ValueError("Нет плана генерации")
    plan = video.load_plan(path)
    if plan["model"] != video.MODEL_ID:
        raise ValueError("Модель плана не соответствует тарифам видеоадаптера")
    return plan


def preview(job, data, payload):
    config = read(job)
    if config["speech"] != "gemini" or payload.get("confirm") is not True:
        raise ValueError("Подтвердите пробную озвучку Gemini")
    text = (data.get("voiceover") or {}).get("text", "").strip()
    if not text or payload.get("text") != text or payload.get("voice") != config["voice"]:
        raise ValueError("Проверьте текст и голос, затем обновите проект")
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("Не задан GEMINI_API_KEY")
    out = job.parent / "audio" / f"preview-{uuid4().hex}.wav"
    out.parent.mkdir(exist_ok=True)
    speech.synthesize(text, out, model=speech.DEFAULT_MODEL, voice=config["voice"],
                      instruction="", key=key,
                      base_url=os.getenv("GEMINI_BASE_URL") or speech.DEFAULT_BASE)
    return out
