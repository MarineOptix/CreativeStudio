"""Plan vertical clips without starting generation or writing project files."""
import json
import re

import openrouter_video as video
import prompt_studio

INSTRUCTION = """Direct a vertical 9:16 commercial. Respond with a single JSON object:
{"script":"short story outline","narration":"one continuous voiceover","scenes":[{"prompt":"English visual generation prompt"}]}.
Write the script and narration in the requested language, defaulting to the brief's language.
Use the scene durations in order. Keep narration below two words per second.
Each English prompt must stand alone, repeat continuity details, describe camera, subject
and action, and fit in 60 words. No captions or generated typography. Use only supplied facts.
Never provide URLs, file paths, or tool calls. No markdown."""


def timing(duration, count):
    if (type(duration) is not int or type(count) is not int
            or not 1 <= count <= 8 or not count <= duration <= min(count * 15, 60)):
        raise ValueError("Выберите 1–8 сцен по 1–15 секунд, не более 60 секунд всего")
    seconds, extra = divmod(duration, count)
    return [seconds + int(i < extra) for i in range(count)]


def clean(text, limit):
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise ValueError("Проверьте текст сценария, озвучку и промпты")
    return text.strip()


def validate(plan, durations):
    if not isinstance(plan, dict) or not isinstance(plan.get("scenes"), list):
        raise ValueError("Ожидается список сцен")
    rows = plan["scenes"]
    if len(rows) != len(durations) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Количество сцен не совпало с заданием")
    return dict(script=clean(plan.get("script"), 2000),
                narration=clean(plan.get("narration"), 1500),
                scenes=[dict(duration=seconds, prompt=clean(row.get("prompt"), 3000))
                        for seconds, row in zip(durations, rows)])


def propose(body):
    durations = timing(body.get("duration"), body.get("count"))
    brief = clean(body.get("brief"), 6000)
    answer = prompt_studio.generate(
        dict(task="script", model=body.get("model"), confirm=body.get("confirm"), brief=brief),
        instruction=INSTRUCTION + f" Provide exactly {len(durations)} scenes. Seconds: {durations}.")
    try:
        if answer["truncated"]:
            raise ValueError("Ответ обрезан. Попробуйте меньше сцен")
        raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", answer["text"], flags=re.I)
        proposal = validate(json.loads(raw), durations)
    except (ValueError, RecursionError) as exc:
        cost = answer["cost"]
        charge = f"${cost}" if isinstance(cost, (int, float)) else "не указана"
        raise ValueError(f"Модель вернула неполный план. Стоимость запроса: {charge}. "
                         "Проект не изменён. Повторный запрос не отправлен.") from exc
    pricing, source = video.pricing_for(False)
    for row in proposal["scenes"]:
        amount, _, _ = video.estimate(dict(duration=row["duration"], resolution="720p"), pricing)
        row["estimate"] = round(amount, 5)
    proposal.update(estimate=round(sum(r["estimate"] for r in proposal["scenes"]), 5),
                    source=source, model=answer["model"], cost=answer["cost"])
    return proposal
