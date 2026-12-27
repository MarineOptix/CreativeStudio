"""Single, explicitly confirmed OpenRouter requests. No automatic retries."""
import os
import re
from openrouter_video import API_BASE, ApiError, http_json

FAMILIES = ("deepseek", "openai", "anthropic", "google", "x-ai")
TASKS = {
    "script": "Write a timed short video script in the brief's language. Include shots and narration.",
    "scene": "Write one English video generation prompt with framing, action, light and camera movement.",
    "improve": "Improve the supplied video prompt in English. Preserve constraints and spatial relationships.",
}


def request(*args, **kwargs):
    try:
        return http_json(*args, **kwargs)[1]
    except ApiError as exc:
        raise RuntimeError(f"OpenRouter HTTP {exc.status}") from None
    except (RuntimeError, OSError, ValueError):
        raise RuntimeError("Нет корректного ответа OpenRouter") from None


def models():
    rows = request("GET", API_BASE + "/models", timeout=20).get("data", [])
    return sorted({row["id"] for row in rows
                   if row.get("id", "").partition("/")[0] in FAMILIES
                   and "text" in row.get("architecture", {}).get("output_modalities", [])
                   and "text" in row.get("architecture", {}).get("input_modalities", [])})


def generate(body, *, instruction=None):
    model, task, brief = (body.get(k) for k in ("model", "task", "brief"))
    if body.get("confirm") is not True:
        raise ValueError("Подтвердите запрос")
    if not isinstance(model, str) or model.partition("/")[0] not in FAMILIES or not re.fullmatch(
            r"[a-z-]+/[A-Za-z0-9._:-]{1,140}", model):
        raise ValueError("Неверный ID модели")
    if not isinstance(task, str) or task not in TASKS or not isinstance(brief, str) or not 1 <= len(brief.strip()) <= 8000:
        raise ValueError("Выберите задачу и введите до 8000 символов")
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise ValueError("Не задан OPENROUTER_API_KEY")
    import budget
    ticket = budget.begin("Режиссёр" if instruction else "Промпт", model)
    result = request("POST", API_BASE + "/chat/completions", key=key, payload={
        "model": model, "max_tokens": 1600,
        "messages": [{"role": "system", "content": (instruction or TASKS[task]) +
                      " Return only the deliverable. Do not invent product claims."},
                     {"role": "user", "content": brief.strip()}]})
    budget.finish(ticket, result)
    choices = result.get("choices") or []
    choice = choices[0] if choices else {}
    text = (choice.get("message") or {}).get("content")
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Нет текста в ответе. Проверьте расход в OpenRouter")
    return {"text": text.strip(), "model": result.get("model") or model,
            "cost": (result.get("usage") or {}).get("cost"),
            "truncated": choice.get("finish_reason") == "length"}
