"""Versioned snapshots, checks and reuse of accepted extraction rules."""

import hashlib
import json
import re
import secrets
from collections import Counter

import browser_mode as br
import engine as e


def memory_path(key):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,40}", key):
        raise ValueError("Неверное имя")
    return e.DATA / "history" / (key + ".json")


def state(key):
    f = memory_path(key)
    return (
        json.loads(f.read_text(encoding="utf8")) if f.exists() else {"events": [], "backups": []}
    )


def store(key, s):
    f = memory_path(key)
    f.parent.mkdir(exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf8")
    tmp.replace(f)


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def fingerprint(p):
    return hashlib.sha256(encode(p).encode()).hexdigest()


def schema(p):
    return (p["plan"], sorted({str(sorted(x.get("fields", {}))) for x in p["items"]}))


def diff(a, b):
    def bucket(p):
        result = {}
        for row in p["items"]:
            k = (row.get("category", ""), row["name"])
            result.setdefault(k, []).append(encode(row))
        return {k: sorted(v) for k, v in result.items()}

    x, y = bucket(a), bucket(b)
    details = []
    counts = {"added": 0, "removed": 0, "changed": 0}
    for key in sorted(set(x) | set(y)):
        before = Counter(x.get(key, []))
        after = Counter(y.get(key, []))
        gone = list((before - after).elements())
        new = list((after - before).elements())
        for i in range(max(len(gone), len(new))):
            op = "added" if i >= len(gone) else "removed" if i >= len(new) else "changed"
            counts[op] += 1
            details.append(
                dict(
                    type=op,
                    before=json.loads(gone[i]) if i < len(gone) else None,
                    after=json.loads(new[i]) if i < len(new) else None,
                )
            )
    for k in ("contacts", "categories"):
        if a.get(k) != b.get(k):
            details.append(dict(type=k, before=a.get(k), after=b.get(k)))
    return dict(**counts, total=len(details), rows=len(b["items"]), details=details)


def record(s, status, message, mode):
    row = dict(time=e.now(), status=status, message=message, mode=mode)
    s["events"] = [row] + s["events"][:19]
    return row


def summary(key):
    s = state(key)
    pending = s.get("pending")
    return dict(
        events=s["events"],
        pending={k: pending[k] for k in ("id", "delta", "source")} if pending else None,
        backups=len(s["backups"]),
    )


def readpage(url, mode, body, get=e.fetch):
    if mode == "capture" and url == e.BASE:
        import snapshot

        return snapshot.page(body), "Браузер · пример"
    if mode == "browser":
        page, stats = br.render(url)
        if stats["skipped"]:
            return page, "Браузер · HTTPS · пропущено ресурсов " + str(stats["skipped"])
        return page, "Браузер · HTTPS"
    if mode == "copy" and url == e.BASE:
        return e.LOCAL.read_text(encoding="utf8"), "Пример из файла"
    if mode == "paste" and body.strip():
        return body, "Загруженный HTML"
    if mode == "dom" and body.strip() and url == e.BASE:
        return body, "Браузер · разбор примера"
    if mode == "http":
        return get(url), "Сайт · HTTPS"
    raise ValueError("Проверьте источник и содержимое HTML.")


def build(b, keys):
    key = b["key"].strip()
    if (
        not re.fullmatch("[a-z][a-z0-9_-]{0,40}", key)
        or key in keys
        or re.fullmatch(r"(health|sites|watch|sample|con|nul|aux|prn|com\d|lpt\d)", key)
    ):
        raise ValueError(
            "Нужно свободное имя из строчных латинских букв, цифр, дефиса и подчёркивания. Начните с буквы."
        )
    url = b["url"].strip()
    e.validate(url)
    task = b["task"].strip()[:220]
    if not task:
        raise ValueError("Опишите нужные данные.")
    mode = b.get("mode", "http")
    page, source = readpage(url, mode, b.get("html", ""))
    selected = b.get("kind", "").strip()
    if selected and not re.fullmatch(r"catalog|table[0-4]|cards|lists|headings", selected):
        raise ValueError("Выберите доступный шаблон.")
    prior = None
    if not selected and b.get("reuse", "yes") == "yes":
        for k in keys:
            old = e.read(k)
            if old["url"] == url and e.norm(old.get("task", "").strip()) == e.norm(task):
                prior = old
                break
    if prior:
        try:
            p = e.generate(page, url, task, key, source, prior["plan"]["kind"])
            if schema(p) != schema(prior) or len(p["items"]) < 0.8 * len(prior["items"]):
                prior = None
        except ValueError:
            prior = None
    if not prior:
        p = e.generate(page, url, task, key, source, selected or None)
    p["mode"] = mode
    p["rule_source"] = (
        "Память · " + prior["id"]
        if prior
        else ("Вручную · " + selected if selected else "Локальная модель")
    )
    e.save(p)
    s = state(key)
    record(s, "created", p["rule_source"] + " · строк " + str(len(p["items"])), mode)
    store(key, s)
    return dict(
        id=key,
        count=len(p["items"]),
        plan=p["plan"],
        url="/api/" + key + "/items",
        rule=p["rule_source"],
    )


def check(b, get=e.fetch):
    key = b["key"]
    old = e.read(key)
    s = state(key)
    mode = b.get("mode", "http")
    if b.get("background") == "yes" and s.get("pending"):
        raise ValueError("Сначала рассмотрите изменения.")
    if mode == "capture" and key != "sample":
        raise ValueError("Неверный источник.")
    try:
        page, source = readpage(old["url"], mode, b.get("html", ""), get)
        if key == "sample":
            p = e.sample(page, source)
        else:
            p = e.generate(page, old["url"], old["task"], key, source, old["plan"]["kind"])
        if mode == "capture":
            p["title"] = old["title"]
        if schema(p) != schema(old):
            raise ValueError("Изменился состав полей. Создайте новый API и проверьте его.")
        if len(p["items"]) < 0.8 * len(old["items"]):
            raise ValueError("Пропало более 20% строк. Проверьте разметку.")
        d = diff(old, p)
        p["mode"] = mode
        p["rule_source"] = old.get("rule_source", "Сохранённое правило")
        if d["total"]:
            s["pending"] = dict(
                id=secrets.token_hex(10),
                base=fingerprint(old),
                snapshot=p,
                source=source,
                delta=d,
            )
            row = record(
                s,
                "review",
                f"Добавлено {d['added']}, удалено {d['removed']}, изменено {d['changed']}. Проверьте различия.",
                mode,
            )
        else:
            s.pop("pending", None)
            row = record(s, "ok", f"Все строки совпали ({d['rows']}).", mode)
    except Exception as ex:
        if isinstance(ex, OSError):
            note = "Нет доступа к источнику. Проверьте подключение или выберите HTML."
        elif isinstance(ex, ValueError):
            note = str(ex)[:210]
        else:
            note = "Не удалось разобрать страницу."
        row = record(s, "error", note + " Текущая версия сохранена.", mode)
        row["background"] = b.get("background") == "yes"
        store(key, s)
        raise ValueError(note) from ex
    row["background"] = b.get("background") == "yes"
    store(key, s)
    return row


def decide(b):
    key = b["key"]
    old = e.read(key)
    s = state(key)
    if b["action"] == "undo" and s["backups"]:
        p = s["backups"].pop(0)
        message = "Восстановлена предыдущая версия."
    else:
        a = s.get("pending")
        if not a or a["id"] != b.get("id") or a["base"] != fingerprint(old):
            raise ValueError("Повторите проверку.")
        if b["action"] == "reject":
            s.pop("pending")
            row = record(s, "rejected", "Изменения отклонены.", a["snapshot"]["mode"])
            store(key, s)
            return row
        if b["action"] != "accept":
            raise ValueError("Проверьте действие.")
        p = a["snapshot"]
        s["backups"] = [old] + s["backups"][:4]
        message = "Изменения приняты."
    s.pop("pending", None)
    row = record(s, "saved", message, p.get("mode", "history"))
    e.save(p)
    store(key, s)
    return row
