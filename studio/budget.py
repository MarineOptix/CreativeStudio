"""Panel-only project budget. The panel operation lock serializes mutations."""
import json
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

_scope = ContextVar("project_budget", default=None)


def run(job, fn, *args):
    token = _scope.set(job)
    try:
        return fn(*args)
    finally:
        _scope.reset(token)


def path(job):
    file = job.parent / "audio" / "budget.json"
    if file.is_symlink() or file.parent.is_symlink() or file.parent.resolve().parent != job.parent.resolve():
        raise ValueError("Недопустимый путь бюджета")
    return file


def read(job):
    file = path(job)
    if not file.exists():
        return dict(limit=None, reserve=None, count=None, rows=[], revision="")
    return json.loads(file.read_text(encoding="utf-8"))


def write(job, state):
    file = path(job)
    file.parent.mkdir(exist_ok=True)
    state["revision"] = uuid4().hex
    tmp = file.with_name(state["revision"] + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as out:
            json.dump(state, out, allow_nan=False)
        tmp.replace(file)
    finally:
        tmp.unlink(missing_ok=True)


def amount(value):
    if type(value) not in (int, float) or not 0 <= value <= 1000000:
        raise ValueError("Укажите сумму от 0 до 1 000 000 USD")
    return Decimal(str(value))


def totals(state):
    actual = held = Decimal(0)
    for row in state["rows"]:
        if row["actual"] is None:
            held += amount(row["held"])
        else:
            actual += amount(row["actual"])
    return actual, held


def summary(job):
    state = read(job)
    actual, held = totals(state)
    return dict(state, actual=float(actual), held=float(held))


def update(job, body):
    state = read(job)
    if state["revision"] != body.get("revision"):
        raise ValueError("Журнал изменился. Обновите данные.")
    if body.get("action") == "settings":
        limit, reserve, count = (body[k] for k in ("limit", "reserve", "count"))
        if limit is not None:
            amount(limit)
            if reserve is None or amount(reserve) <= 0:
                raise ValueError("Для бюджета нужен положительный резерв на запрос")
        if reserve is not None:
            amount(reserve)
        if count is not None and (type(count) is not int or not 0 <= count <= 1000000):
            raise ValueError("Укажите целое число запросов")
        state.update(limit=limit, reserve=reserve, count=count)
    elif body.get("action") == "settle":
        row = next((r for r in state["rows"] if r["id"] == body.get("id")), None)
        if not row or row.get("source") == "api":
            raise ValueError("Эта запись недоступна для ручной сверки")
        row.update(actual=float(amount(body.get("actual"))), source="manual")
    else:
        raise ValueError("Неизвестная операция")
    write(job, state)
    return summary(job)


def begin(kind, model, estimate=None):
    job = _scope.get()
    if job is None:
        return None
    state = read(job)
    if state["count"] is not None and len(state["rows"]) >= state["count"]:
        raise ValueError("Достигнут лимит запросов проекта")
    hold = amount(estimate if estimate is not None else state["reserve"] or 0)
    if state["limit"] is not None:
        if any(r["actual"] is None and r["held"] == 0 and r["estimate"] is None for r in state["rows"]):
            raise ValueError("Сверьте операции без резерва в разделе «Бюджет»")
        if sum(totals(state)) + hold > amount(state["limit"]) or state["limit"] == 0:
            raise ValueError("Недостаточно бюджета проекта. Проверьте расходы и резервы.")
    row = dict(id=uuid4().hex, date=datetime.now(timezone.utc).isoformat(), kind=kind,
               model=str(model)[:160], actual=None, estimate=estimate, held=float(hold), source="pending")
    state["rows"].append(row)
    write(job, state)
    return job, state, row


def finish(ticket, response):
    if ticket is None:
        return
    job, state, row = ticket
    cost = (response.get("usage") or {}).get("cost")
    if cost is not None:
        try:
            row.update(actual=float(amount(float(cost))), source="api")
        except (TypeError, ValueError, OverflowError):
            return
        write(job, state)
